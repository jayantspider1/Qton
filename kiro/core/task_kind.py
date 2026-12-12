"""What kind of task is it? Plain Python, a few words per kind. It only helps to rank lessons: no hit means "unknown",
and an unknown or wrong kind never hides a lesson by itself."""
import re

KINDS = ("files", "browser", "apps", "coding", "research", "settings")
ABOUT = {
    "files": "making, changing, sorting or finding files, folders, documents, pictures",
    "browser": "using websites: open, read, fill in, download, look up times or shop prices",
    "apps": "using a Windows program: Office, email, editor, calculator, recorder",
    "coding": "writing, running, testing or repairing programs, scripts, databases, web pages, Git",
    "research": "answering, explaining, translating, summarising, comparing, calculating",
    "settings": "the PC itself: network, printer, disk space, updates, reminders, sound",
}
_WORDS = {
    "files": r"files?|folders?|director(y|ies)|documents?|desktop|downloads?|pictures?|photos?|images?|pdfs?|csv|json|docx?|svg|"
             r"txt|zip|rename|copy|move|save|notes?|invoices?|bills?|drawing|draw|sketch|illustration|logo|backups?|archive",
    "browser": r"websites?|web ?pages?|sites?|browser|online|https?|www|links?|download|homepage|sign (me )?up|register|"
               r"shops?|stores?|trains?|bus(es)?|flights?|tickets?|headlines?",
    "apps": r"excel|word|powerpoint|outlook|blender|notepad|paint|calculator|vs ?code|visual studio|editor|spreadsheets?|sheets?|"
            r"emails?|mails?|message|record(ing)?|app|program",
    "coding": r"python|scripts?|code|functions?|tests?|pytest|html|web ?page|website|javascript|css|database|sqlite|\.py|\.db|\.bat|batch|"
              r"git|commit|repo|bug|crash(es|ed)?|debug|error|program|\w+\.(py|db|js|html|bat|sql)",
    "research": r"what|why|how|who|which|explain|research|find out|compare|versus|vs|difference|translate|translation|telugu|hindi|"
                r"summar(y|ize|ise)|gist|calculate|solve|percent|price|cost|much|many|better|sources?|health",
    "settings": r"wifi|wi-fi|internet|vpn|network|print(er)?|disk|storage|space|updates?|restart|reboot|reminders?|remind|alarm|"
                r"volume|brightness|settings?|bluetooth|computer|pc|windows",
}
_RX = {k: re.compile(rf"(?<![\w])(?:{v})(?![\w])", re.I) for k, v in _WORDS.items()}


def task_kinds(text: str) -> list[str]:
    """All kinds that could fit. [] = unknown."""
    return [k for k in KINDS if _RX[k].search(text or "")]
