"""What the user's own words ask for: which folder, which file name.

Two readers work on this, and they have to agree before Python calls something wrong:
1. read_request(): plain rules. 'sure' is only set when the sentence leaves no doubt ("save it on my desktop").
2. Claude's checker lists what the user asked for ('wanted'). It only counts where the user's words really contain that
   folder or name, so Claude cannot make one up, and "Desktop" always means the folder Windows calls Desktop.
"""
import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from .. import paths

PLACES = {"desktop": "Desktop", "documents": "Documents", "document": "Documents", "downloads": "Downloads",
          "download": "Downloads", "pictures": "Pictures", "picture": "Pictures", "photos": "Pictures",
          "videos": "Videos", "video": "Videos", "music": "Music", "workspace": "Workspace"}
PLAIN = {"desktop", "documents", "downloads", "pictures", "videos", "workspace"}      # clear without "my" or "folder"
VERBS = {"create", "make", "save", "write", "generate", "export", "draw", "build", "put", "store", "copy", "move",
         "download", "place", "produce", "render", "add"}
NEW_FILE = {"create", "make", "save", "write", "generate", "export", "draw", "build", "store", "produce", "render"}
PREPS = {"on", "onto", "to", "in", "into", "inside", "under", "at"}
OWN = {"my", "the", "your", "our"}
NOT = {"not", "don't", "dont", "never", "no", "without", "instead"}
DOUBT = {"of", "from", "about", "for", "with", "using", "that", "which", "where", "based", "like", "than", "as"}
EXTENSIONS = set("""txt md csv json xml svg html htm css js ts py ps1 bat pdf docx doc xlsx xls pptx ppt png jpg jpeg gif webp bmp
ico mp3 wav mp4 mov zip log ini yaml yml rtf tex sql""".split())
_TOKEN = re.compile(r"\"[^\"]+\"|[^\s\"]+")
_CLAUSE = re.compile(r"(?:[.!?;:,](?=\s|$)|\n|\b(?:and|then|but|so)\b)", re.I)


@dataclass
class Wanted:
    place: str = ""             # Desktop, Documents, ... or "" when a full path was given
    folder: Path | None = None  # the real folder
    name: str = ""              # file or folder name
    sure: bool = False
    by: str = "words"           # words | claude


def place_folder(place: str) -> Path:
    return paths.WORKSPACE if place == "Workspace" else paths.user_folder(place)


def _place_word(token: str) -> tuple[str, str]:
    """('desktop', 'Reports') for 'Desktop\\Reports'. Small typing mistakes are fine ('dekstop')."""
    head, _, rest = token.strip("\"'()[]").replace("/", "\\").partition("\\")
    word = re.sub(r"[^a-z']", "", head.lower()).removesuffix("'s")
    if word in PLACES:
        return word, rest
    if len(word) >= 6:
        near = difflib.get_close_matches(word, PLAIN, n=1, cutoff=0.82)
        if near:
            return near[0], rest
    return "", ""


def _file_name(token: str) -> str:
    t = token.strip("\"'()[]`*,").rstrip(".:;!?")
    if "\\" in t or "/" in t:
        return ""
    stem, dot, ext = t.rpartition(".")
    return t if dot and stem and ext.lower() in EXTENSIONS else ""


def _clauses(text: str):
    start = 0
    for m in _CLAUSE.finditer(text):
        yield text[start:m.start()]
        start = m.end()
    yield text[start:]


def _ordered(words: list[str], i: int) -> bool:
    """'you put it in Documents' tells what happened; 'can you put it in Documents' is a request."""
    if i == 0 or words[i] != "put":
        return True
    if words[i - 1] in ("it", "was", "were", "been", "have", "had", "has", "already", "they", "he", "she", "we"):
        return False
    return words[i - 1] not in ("you", "i") or (i > 1 and words[i - 2] in (
        "can", "could", "would", "will", "if", "please", "should", "want", "must"))


def read_request(text: str) -> list[Wanted]:
    out = []
    for clause in _clauses(str(text or "")):
        tokens = _TOKEN.findall(clause)
        words = [re.sub(r"[^a-z']", "", t.lower()) for t in tokens]
        verb = next((i for i, w in enumerate(words) if w in VERBS and _ordered(words, i)), None)
        if verb is None or NOT & set(words[:verb]):
            continue
        name, name_at = "", -1
        for i in range(verb + 1, len(tokens)):
            name = _file_name(tokens[i])
            if name:
                name_at = i
                break
        clear_name = bool(name) and words[verb] in NEW_FILE and not (DOUBT - {"as"}) & set(words[verb + 1:name_at]) \
            and not PREPS & set(words[verb + 1:name_at])
        place = None
        for i in range(verb + 1, len(tokens)):
            if words[i] not in PREPS:
                continue
            j = i + 1
            own = j < len(tokens) and words[j] in OWN
            j += own
            if j >= len(tokens):
                break
            full = tokens[j].strip("\"'")
            between = words[verb + 1:i]
            if re.match(r"^[A-Za-z]:[\\/]", full):
                p = Path(full.rstrip(".,"))
                place = Wanted("", p.parent if _file_name(p.name) else p, _file_name(p.name))
            else:
                word, rest = _place_word(tokens[j])
                folder_word = j + 1 < len(words) and words[j + 1] in ("folder", "directory")
                if not word or not (word in PLAIN or folder_word or (own and words[i + 1] == "my" and word != "video"
                                                                      and word != "picture")):
                    continue
                folder = place_folder(PLACES[word])
                place = Wanted(PLACES[word], folder / rest if rest else folder)
            if NOT & set(words[verb:i]):
                place = None
                continue
            if clear_name and name_at < i:
                place.sure = not DOUBT & set(words[name_at + 1:i])
            else:
                place.sure = len(between) <= 4 and not (DOUBT | PREPS) & set(between)
            break
        if place:
            place.name = place.name or (name if clear_name else "")
            out.append(place)
        elif clear_name:
            out.append(Wanted(name=name, sure=True))
    return out


def ground_claude(text: str, wanted: list[dict]) -> list[Wanted]:
    """Claude's reading of the request, reduced to what the user's words really contain."""
    low = str(text or "").lower()
    words = re.findall(r"\S+", low)
    named = {}                  # place -> is there a mention that is not "from ..."?
    for i, w in enumerate(words):
        word, _ = _place_word(w)
        if word:
            before = [re.sub(r"[^a-z']", "", x) for x in words[max(0, i - 2):i]]
            named[PLACES[word]] = named.get(PLACES[word], False) or "from" not in before
    out = []
    for w in wanted or []:
        place, raw = str(w.get("place") or ""), str(w.get("path") or "").strip().strip('"')
        name = str(w.get("name") or "").strip()
        name = name if name and name.lower() in low else ""
        folder = None
        if place in set(PLACES.values()) and named.get(place):
            folder = place_folder(place)
            sub = raw.replace("/", "\\").strip("\\")
            if sub and not re.match(r"^[A-Za-z]:", sub) and sub.lower().split("\\")[-1] in low \
                    and _place_word(sub.split("\\")[-1])[0] != place.lower():
                head, _, rest = sub.partition("\\")
                sub = rest if _place_word(head)[0] and PLACES[_place_word(head)[0]] == place else sub
                folder = folder / sub if sub else folder
        elif place == "path" and re.match(r"^[A-Za-z]:[\\/]", raw) and raw.lower().rstrip("\\/") in low:
            folder = Path(raw)
            if _file_name(folder.name):
                name, folder = name or folder.name, folder.parent
        if folder or name:
            out.append(Wanted(place if folder else "", folder, name, sure=True, by="claude"))
    return out


def combine(text: str, from_words: list[Wanted], claude: list[dict] | None) -> list[Wanted]:
    """What Python may hold KIRO to: clear words, and readings that the words and Claude share."""
    agreed = ground_claude(text, claude or [])
    out = [w for w in from_words if w.sure]
    for c in agreed:
        same = next((w for w in out if (not c.folder or not w.folder or str(w.folder).lower() == str(c.folder).lower())
                     and (not c.name or not w.name or c.name.lower() == w.name.lower())), None)
        if same is None:
            out.append(c)
        else:
            same.folder, same.place, same.name = same.folder or c.folder, same.place or c.place, same.name or c.name
    return out
