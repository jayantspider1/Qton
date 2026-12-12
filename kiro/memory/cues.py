"""Conditions of a lesson that Python can check in a request: what is done, which details are in it, which words.

The meaning search compares whole sentences. That is not enough for a rule that hangs on a small part of a request: "Tell the
landlord that the tap drips" is about a tap, but the rule for letters matters. Claude writes the conditions once, when a lesson is saved.
Checking them costs nothing, and you can read them in the Memory tab.
"""
import json
import math
import re
from functools import lru_cache

ACTIONS = {
    "make": ("make, write, draw, build, save or export something new",
             r"creat\w*|mak(e|es|ing)|writ(e|es|ing)|draft\w*|draw\w*|design\w*|sketch\w*|build\w*|generat\w*|export\w*|sav(e|es|ing)|produc\w+|compos\w+|prepar\w+|"
             r"set(ting)? up|put together|note( down)?|jot\w*|record|start a|convert\w*|turn .{1,60} into|put .{1,80} (in|into|on|onto)|(need|want|like) (a|an|some)( \w+){1,4}|new \w+|give me (a|an)|"
             r"scrap\w+|collect\w*|download\w*|type up|print out"),
    "change": ("change, repair, extend, shorten or rewrite something that is already there",
               r"chang\w*|updat\w*|edit\w*|fix\w*|repair\w*|correct\w*|replac\w*|modif\w+|adjust\w*|re-?writ\w+|extend\w*|add\w*|insert\w*|append\w*|increas\w*|reduc\w*|"
               r"improv\w*|shorten\w*|rais\w+|lower|swap\w*|sort\w*|mark\w*|tick|clean\w*|tidy|translate|convert\w*|turn \w+ (on|off)|went (up|down)|remove|delete the|take out|"
               r"(does not|doesn'?t|don'?t|won'?t|not) (work\w*|start\w*|run\w*)|wrong|broken|bugs?|crash\w*|errors?|too slow|faster|instead of|should (be|say|show|return|print|add|read)|"
               r"is now|are now|set .{1,50} to|mak\w+ .{1,60} (bigger|smaller|shorter|longer|faster|red|blue|green|bold)"),
    "rename": ("give a file or folder another name", r"renam\w*|call (it|them)|new names?|(other|different|better) names?"),
    "move": ("copy, move, back up or sort files into folders",
             r"mov(e|es|ing)|cop(y|ies|ying)|back ?up\w*|transfer\w*|put (it|them|all|the|my) .{0,60} (in|into|on|to)|sort .{1,60} into|archiv\w+|duplicat\w+|sync\w*"),
    "delete": ("delete files or data", r"delet\w*|remov\w*|eras\w*|clear\w*|empty|trash|get rid|throw (away|out)|wip(e|ing)|clean(ing)? (up|out)|uninstall\w*"),
    "find": ("find, open, show, read or list something", r"find\w*|search\w*|open\w*|show\w*|look\w*|read\w*|list\w*|where|which|check\w*|count\w*|see"),
    "ask": ("answer, explain, calculate or look something up",
            r"what\w*|why|how|who|when|where|which|explain\w*|tell me|is (it|there|this)|are there|can i|should i|compar\w*|calculat\w*|summar\w*|research\w*|look up|mean(s|ing)?"),
    "send": ("send, post, submit, book, order or sign up",
             r"send\w*|submit\w*|post\w*|regist\w*|sign (me |him |her |us )?up|book\w*|order\w*|repl(y|ies|ying)|e?-?mail\w*|invit\w*|message|text (him|her|them|my)|shar(e|ing)|upload\w*|forward\w*"),
    "run": ("start, install or test a program", r"run\w*|install\w*|start\w*|launch\w*|execut\w*|test\w*|deploy\w*|schedul\w*"),
}
_MONTH = r"(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t|tember)?|oct(ober)?|nov(ember)?|dec(ember)?)"
DETAILS = {
    "date": ("a date, a weekday, or words like tomorrow or next week",
             rf"\d{{1,2}}(st|nd|rd|th)?\.? (of )?{_MONTH}|{_MONTH} \d{{1,4}}|\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[./]\d{{1,2}}([./]\d{{2,4}})?|"
             r"(mon|tues|wednes|thurs|fri|satur|sun)days?|tomorrow|tonight|yesterday|today|(next|this|last|coming) (week|month|year|weekend)|the \d{1,2}(st|nd|rd|th)"),
    "time": ("a time of day or a duration", r"\d{1,2}[:.]\d{2}( ?[ap]m)?|\d{1,2} ?[ap]\.?m\.?|\d+ ?(hours?|hrs?|h|minutes?|mins?|seconds?)|noon|midnight|o'?clock|(morning|afternoon|evening)s?"),
    "phone": ("a phone number", r"\+?\d[\d -]{7,14}\d(?!\d)|phone|mobile|cell|whatsapp"),
    "money": ("an amount of money, a price or a cost", r"[€$£₹¥] ?\d|\d[\d.,]* ?(euros?|eur|dollars?|usd|bucks|rupees?|inr|rs\.?|pounds?|gbp|€|\$|£|₹)|price\w*|costs?|salary|rent|budget|fees?|paid|pays?|expenses?"),
    "temperature": ("a temperature", r"\d+ ?(°|º|degrees?|deg)( ?[cf])?|\d+ ?[cf]\b|celsius|fahrenheit|temperatures?"),
    "measure": ("a length, weight, size or amount with a unit", r"\d[\d.,]* ?(mm|cm|m|km|inch(es)?|feet|ft|miles?|g|gr|grams?|kg|lbs?|pounds?|oz|ounces?|ml|cl|l|lit(er|re)s?|cups?|gb|mb|kb|px|pixels?|percent|%)"),
    "email": ("an e-mail address", r"[\w.+-]+@[\w-]+\.\w+"),
    "web": ("a web address or a web page", r"https?://\S+|www\.\S+|\w+\.(com|org|net|de|in|io|html?)|web ?(page|site)s?|url|link"),
    "file": ("the name of a file, like notes.txt", r"[\w()\[\]-]+\.[a-z][a-z0-9]{1,4}(?![\w/])"),
    "folder": ("a folder or a place on the PC", r"folders?|director(y|ies)|desktop|documents|downloads|pictures|[a-z]:\\\S*|\w+\\\w+"),
    "number": ("a number or an amount of things", r"\d+|(two|three|four|five|six|seven|eight|nine|ten|twelve|dozen|hundred|thousand)"),
    "person": ("the name of a person", r"(?:(?<=\w )|(?<=, ))(?-i:[A-Z][a-z]{2,} [A-Z][a-z]{2,}|(?<=for )[A-Z][a-z]{2,}|(?<=to )[A-Z][a-z]{2,}|(?<=from )[A-Z][a-z]{2,}|(?<=with )[A-Z][a-z]{2,})"),
}
CUE_SCHEMA = {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["actions", "details", "words"], "properties": {
    "actions": {"type": "array", "items": {"type": "string", "enum": list(ACTIONS)}},
    "details": {"type": "array", "items": {"type": "string", "enum": list(DETAILS)}},
    "words": {"type": "array", "items": {"type": "string"}}}}, "description":
    "1 to 3 sets of conditions that a small program checks in the request. They must also find requests whose SUBJECT has nothing to do with the rule, "
    "where the rule matters only for a part (a rule about letters matters for 'tell the landlord that the tap drips'). A set fits when ALL its parts that are "
    "not empty fit. "
    "actions: what is done, one of them is enough, empty = any: " + "; ".join(f"{k} = {v[0]}" for k, v in ACTIONS.items()) + ". "
    "details: what the request contains, ALL of them are needed, empty = nothing special: " + "; ".join(f"{k} = {v[0]}" for k, v in DETAILS.items()) + ". "
    "words: ONE of them is enough, empty = no word is needed. If the rule is for a kind of thing, give 10 to 25 words that people use for it, in their basic "
    "form, with everyday words, narrower kinds and file endings (for letters: letter, email, mail, invitation, message, note, request, reply, complaint, "
    "application). No words that only describe the rule itself, and no words that stand in most requests. If the rule is about every action of a kind (each "
    "change of a file), leave words empty and use actions and details."}
_ACTION = {k: re.compile(rf"(?<!\w)(?:{v[1]})(?!\w)", re.I) for k, v in ACTIONS.items()}
_DETAIL = {k: re.compile(rf"(?<!\w)(?:{v[1]})" if k in ("money", "web", "folder", "phone", "person") else rf"(?<![\w])(?:{v[1]})(?!\w)", re.I) for k, v in DETAILS.items()}


def _stem(w: str) -> str:
    for s in ("ations", "ation", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s", "e", "y"):
        if w.endswith(s) and len(w) - len(s) >= 3:
            return w[:-len(s)]
    return w


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[^\W_]+", text.lower())]


@lru_cache(maxsize=4096)
def _word_rx(word: str):
    parts = _tokens(word)
    if sum(map(len, parts)) < 2:            # a sign like °F would fit every single f
        return None
    return re.compile(r"(?:^| )" + " ".join(map(re.escape, parts)) + r"(?: |$)") if parts else None


class Seen:
    """What Python sees in one request."""

    def __init__(self, text: str):
        t = re.sub(r"\{\w+\}|https?://\S+", " web.html ", text)[:4000]
        self.actions = {k for k, rx in _ACTION.items() if rx.search(t)}
        self.details = {k for k, rx in _DETAIL.items() if rx.search(t)}
        self.line = " ".join(_tokens(t))
        self.endings = {m.lower() for m in re.findall(r"(?<=\w)\.([A-Za-z][A-Za-z0-9]{1,4})(?![\w/])", t)}

    def has(self, word: str) -> bool:
        w = word.strip().lower()
        if w.startswith(".") and w[1:].isalnum():
            return w[1:] in self.endings or bool(re.search(rf"(?:^| ){re.escape(_stem(w[1:]))}(?: |$)", self.line))
        rx = _word_rx(w)
        return bool(rx and rx.search(self.line))


def parts(cue: dict, seen: Seen) -> list[bool]:
    """Which of the parts that are not empty fit."""
    out = []
    if cue.get("actions"):
        out.append(bool(seen.actions & set(cue["actions"])))
    if cue.get("details"):
        out.append(set(cue["details"]) <= seen.details)
    if cue.get("words"):
        out.append(any(seen.has(w) for w in cue["words"]))
    return out


def load(text) -> list[dict]:
    try:
        cues = json.loads(text or "[]") if isinstance(text, str) else (text or [])
    except ValueError:
        return []
    return [c for c in cues if isinstance(c, dict) and (c.get("actions") or c.get("details") or c.get("words"))]


def _says(hits: int, n: int) -> float:
    """0..1: how much it says that something fits, when it also fits `hits` of `n` everyday requests."""
    return math.log((n + 1) / (hits + 1)) / math.log(n + 1) if n else 1.0


def weights(cue: dict, background: list[Seen]) -> dict:
    """For each word of the set (or '' for a set without words): how much it says. 'csv' says a lot, 'list' little."""
    rest = {**cue, "words": []}
    base = [s for s in background if all(parts(rest, s))]
    return {w: _says(sum(s.has(w) for s in base), len(background)) for w in cue["words"]} if cue.get("words") else {"": _says(len(base), len(background))}


def fit(cues: list[dict], says: list[dict], seen: Seen) -> tuple[float, float, float]:
    """(value of the best set that fits completely, best share of fitting parts, how many of its words are there)"""
    full = part = many = 0.0
    for c, w in zip(cues, says):
        p = parts(c, seen)
        part = max(part, sum(p) / len(p))
        if all(p):
            hit = {_tokens(x)[0] if _tokens(x) else x: v for x, v in w.items() if not x or seen.has(x)}
            full, many = max(full, *hit.values()), max(many, min(len(hit) if "" not in hit else 0, 3) / 3)
    return full, part, many


def in_words(cue: dict) -> str:
    """For the Memory tab."""
    out = []
    if cue.get("actions"):
        out.append("you want to " + " or ".join(a if a != "ask" else "know" for a in cue["actions"] if a in ACTIONS) + " something")
    if cue.get("details"):
        out.append("it names " + " and ".join(re.split(r",| or ", DETAILS[d][0])[0].replace("the name of ", "") for d in cue["details"] if d in DETAILS))
    if cue.get("words"):
        out.append("it has a word like " + ", ".join(cue["words"][:6]))
    return " and ".join(out)
