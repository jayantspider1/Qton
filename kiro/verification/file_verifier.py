"""Files: is it there, is it the right content, is it in the folder you asked for, can it be opened?"""
import csv
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from ..paths import shown_name
from ..security.permissions import is_under
from .evidence import Evidence, file_sha
from .facts import Fact
from .request import Wanted

READ_LIMIT = 30_000_000
_PATH = re.compile(r"[A-Za-z]:\\[^\"`*<>|?\r\n]+")


def _size(n: int) -> str:
    return f"{n} bytes" if n < 10_000 else f"{n / 1024:.0f} KB" if n < 5_000_000 else f"{n / 1048576:.1f} MB"


# ---------- what the tools said they did ----------
def check_files(ev: Evidence) -> list[Fact]:
    out = []
    for p, e in ev.files.items():
        later = ev.last_outside > e.n               # a command or an app may have changed it on purpose
        there = p.exists()
        if not e.exists:
            if there:
                out.append(Fact("file", str(p), f"gone ({e.how})", "still there", None if later else False))
            else:
                out.append(Fact("file", str(p), f"gone ({e.how})", "gone", True))
            continue
        if not there:
            out.append(Fact("file", str(p), f"a {'folder' if e.folder else 'file'} ({e.how})", "nothing there",
                            None if later else False))
            continue
        if e.folder:
            out.append(Fact("file", str(p), "a folder", "a folder" if p.is_dir() else "a file", p.is_dir()))
            continue
        size = p.stat().st_size
        hidden = f"; Windows shows it as '{shown_name(p)}'" if shown_name(p) != p.name else ""
        out.append(Fact("file", str(p), f"a file ({e.how})", f"a file, {_size(size)}{hidden}", True))
        if e.sha:
            same = file_sha(p) == e.sha
            found = "the content is as KIRO saved it" if same else ("changed later by a command or app" if later else "other content")
            out.append(Fact("content", str(p), "the content KIRO saved", found, True if same else None if later else False))
        elif e.tail:
            with open(p, "rb") as f:
                f.seek(max(0, size - len(e.tail)))
                same = f.read() == e.tail
            out.append(Fact("content", str(p), "the added text at the end", "it is there" if same else
                            "changed later by a command or app" if later else "it is not there",
                            True if same else None if later else False))
    return out


# ---------- can the file really be opened? ----------
def _table(data: bytes) -> str:
    text = data.decode("utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if r]
    if not rows:
        raise ValueError("it has no rows")
    widths = {len(r) for r in rows}
    if len(widths) > 1:
        raise ValueError(f"its rows have different lengths ({min(widths)} to {max(widths)} columns)")
    return f"{len(rows)} rows, {len(rows[0])} columns, separator '{dialect.delimiter}'"


def _tag(el) -> str:
    return str(el.tag).rsplit("}", 1)[-1]


def _office(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        if z.testzip():
            raise ValueError("it is damaged")
        if sum(i.file_size for i in z.infolist()) > 300_000_000:
            raise ValueError("it is too big to look into")
        names = z.namelist()
        if p.suffix.lower() == ".xlsx":
            book = ElementTree.fromstring(z.read("xl/workbook.xml"))
            sheets = [el.get("name") for el in book.iter() if _tag(el) == "sheet"]
            if not sheets:
                raise ValueError("it has no sheets")
            cells = 0
            for n in names:
                if re.match(r"xl/worksheets/[^/]+\.xml$", n):
                    cells += sum(1 for el in ElementTree.fromstring(z.read(n)).iter() if _tag(el) == "c" and len(el))
            return f"an Excel file with {len(sheets)} sheet(s) ({', '.join(map(str, sheets[:5]))}), {cells} filled cells"
        if p.suffix.lower() == ".docx":
            doc = ElementTree.fromstring(z.read("word/document.xml"))
            words = " ".join(el.text or "" for el in doc.iter() if _tag(el) == "t").split()
            return f"a Word file with {len(words)} words"
        slides = [n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        if not slides:
            raise ValueError("it has no slides")
        return f"a PowerPoint file with {len(slides)} slide(s)"


def _pdf(p: Path) -> str:
    from ..tools import proc
    from ..tools.preview import PDF_SCRIPT
    with open(p, "rb") as f:
        if b"%PDF-" not in f.read(1024):
            raise ValueError("it does not start like a PDF")
    # Page 0 does not exist: Windows' own PDF reader opens the file, tells the number of pages and stops (code 4).
    r = proc.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PDF_SCRIPT], cwd=str(p.parent),
                 timeout=40, env={**os.environ, "KIRO_PDF_IN": str(p), "KIRO_PDF_PAGE": "0",
                                  "KIRO_PDF_OUT": os.path.join(tempfile.gettempdir(), "kiro_never_written.png")})
    pages = re.search(r"pages=(\d+)", r.out)
    if r.code != 4 or not pages or pages[1] == "0":
        raise ValueError("Windows cannot open it as a PDF")
    return f"a PDF with {pages[1]} page(s)"


def _look_inside(p: Path) -> str:
    """What the file really is. '' = KIRO has no check for this type. Raises when the file is broken."""
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return _pdf(p)
    if suffix in (".xlsx", ".docx", ".pptx"):
        return _office(p)
    if suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff"):
        from PIL import Image
        with Image.open(p) as img:
            kind = img.format
            img.load()
            if kind != {".jpg": "JPEG", ".jpeg": "JPEG", ".tif": "TIFF"}.get(suffix, suffix[1:].upper()):
                raise ValueError(f"it is really a {kind} picture")
            return f"a {kind} picture, {img.width} x {img.height}"
    if suffix == ".zip":
        with zipfile.ZipFile(p) as z:
            if z.testzip():
                raise ValueError("it is damaged")
            return f"a ZIP file with {len(z.namelist())} item(s)"
    if suffix not in (".json", ".csv", ".svg", ".xml"):
        return ""
    data = p.read_bytes()
    if suffix == ".json":
        v = json.loads(data.decode("utf-8-sig"))
        return f"valid JSON ({type(v).__name__}" + (f", {len(v)} entries)" if isinstance(v, (dict, list)) else ")")
    if suffix == ".csv":
        return _table(data)
    root = ElementTree.fromstring(data)
    if suffix == ".svg":
        if _tag(root) != "svg":
            raise ValueError("its first element is not <svg>")
        if "{http://www.w3.org/2000/svg}" not in root.tag:
            raise ValueError("the SVG namespace (xmlns) is missing, so browsers do not draw it")
        shapes = sum(1 for _ in root.iter()) - 1
        if not shapes:
            raise ValueError("it has no shapes")
        return f"an SVG picture with {shapes} elements"
    return "valid XML"


def check_format(p: Path) -> Fact | None:
    """None when there is nothing to check for this type of file."""
    expected = f"a file that opens as {p.suffix[1:].upper()}"
    try:
        size = p.stat().st_size
        if size > READ_LIMIT:
            return None
        if size == 0:
            return Fact("format", str(p), "a file with content", "an empty file", None)
        found = _look_inside(p)
    except PermissionError as e:
        return Fact("format", str(p), expected, f"not readable now ({e.strerror})", None)
    except Exception as e:
        return Fact("format", str(p), expected, "a problem: " + (" ".join(str(e).split())[:160] or type(e).__name__),
                    False)
    return Fact("format", str(p), expected, found, True) if found else None


# ---------- files that a command made ----------
def new_in(folder: Path, since: float, name: str = "", limit: int = 3000) -> list[Path]:
    """Files and folders in this folder (and one level below) that are new or changed since the task started."""
    out, seen, level = [], 0, [folder]
    for depth in (0, 1):
        below = []
        for d in level:
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for e in entries:
                seen += 1
                if seen > limit:
                    return out
                try:
                    st, is_dir = os.stat(e.path, follow_symlinks=False), e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                stamp = st.st_ctime if is_dir else max(st.st_mtime, st.st_ctime)
                if stamp >= since and (not name or e.name.lower() == name.lower()):
                    out.append(Path(e.path))
                if is_dir and depth == 0:
                    below.append(Path(e.path))
        level = below
    return out


def named_in_answer(text: str) -> list[Path]:
    """Full paths in KIRO's answer. A path may contain spaces, so words are cut from the end until it exists."""
    out = []
    for m in _PATH.finditer(text or ""):
        raw = m.group(0).rstrip(" .,;:)]'")
        for _ in range(12):
            try:
                if Path(raw).exists():
                    out.append(Path(raw))
                    break
            except OSError:
                pass
            cut = re.sub(r"[\s.,;:)\]']+[^\s\\]*$", "", raw)
            if cut == raw or len(cut) < 4:
                break
            raw = cut
    return list(dict.fromkeys(out))


# ---------- the folder and the name you asked for ----------
def check_wanted(ev: Evidence, wanted: list[Wanted], made: list[Path], nothing_is_fine: bool) -> list[Fact]:
    """made: what KIRO made (files found in the right folder are added). nothing_is_fine: KIRO asked you something,
    or you said no to an action, so a missing file is not a mistake."""
    out = []
    for w in wanted:
        in_place = [p for p in made if not w.folder or (is_under(p, w.folder) and p != w.folder)]
        hits = [p for p in in_place if not w.name or p.name.lower() == w.name.lower()]
        # Only a command, an app or the browser can make files KIRO's own tools do not know about. Without one, a new
        # file in the folder is not from this task (it may be yours, or from the task just before).
        if not hits and w.folder and (ev.last_outside or ev.page):
            hits = new_in(w.folder, ev.started, w.name)
            made += [p for p in hits if p not in made]
        where = f"in your {w.place} folder ({w.folder})" if w.place else f"in {w.folder}" if w.folder else ""
        expected = " ".join(x for x in (f"'{w.name}'" if w.name else "the result", where) if x)
        kind, subject = ("place", "Right folder") if w.folder else ("name", "Right name")
        if hits:
            out.append(Fact(kind, subject, expected, str(hits[0]), True))
        elif not made and nothing_is_fine:
            out.append(Fact(kind, subject, expected, "nothing was made (KIRO asked you, or an action was declined)", None))
        else:
            found = ", ".join(str(p) for p in made[:3]) if made else "nothing new there"
            out.append(Fact(kind, subject, expected, found, False))
    return out
