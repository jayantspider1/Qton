"""Independent checks. After a task, plain Python looks at the PC itself: files, formats, code, apps, web pages.

No AI takes part here. Claude says what it did; these checks say what is really there. A failed check always wins over
Claude's opinion (see learning/evaluator.py).
"""
from pathlib import Path

from . import browser_verifier, code_verifier, desktop_verifier, file_verifier
from .evidence import Evidence
from .facts import Fact, problem_text
from .request import Wanted, combine, read_request

__all__ = ["Evidence", "Fact", "Verifier", "problem_text", "read_request"]


class Verifier:
    def __init__(self, *, may_look, state: dict):
        self.may_look = may_look        # may_look(path): the same file rules as for KIRO's tools
        self.state = state

    @staticmethod
    def _try(part, *args) -> list[Fact]:
        """A check that breaks must not break the task. It is reported as 'not decided'."""
        try:
            return part(*args)
        except Exception as e:
            return [Fact("check", part.__name__.replace("_", " "), "a working check",
                         f"{type(e).__name__}: {e}"[:200], None)]

    def results(self, ev: Evidence, answer: str) -> list[Path]:
        """Everything the task made: with KIRO's file tools, and new files its answer names (made by a command)."""
        made = ev.results()
        for p in file_verifier.named_in_answer(answer):
            try:
                st = p.stat()
                if p not in made and max(st.st_mtime, st.st_ctime) >= ev.started and self.may_look(p):
                    made.append(p)
            except OSError:
                pass
        return made

    def _formats(self, files: list[Path]) -> list[Fact]:
        found = [file_verifier.check_format(p) for p in files if p.is_file() and self.may_look(p)]
        return [f for f in found if f]

    def facts(self, ev: Evidence, answer: str) -> list[Fact]:
        """What can be checked without knowing what the user wanted."""
        made = self.results(ev, answer)
        out = self._try(file_verifier.check_files, ev)
        out += [Fact("file", str(p), "a file named in the answer", "it is there", True) for p in made if p not in ev.files]
        out += self._try(self._formats, made)
        out += self._try(code_verifier.check_code, ev, made)
        out += self._try(desktop_verifier.check_apps, ev)
        out += self._try(desktop_verifier.check_typed, ev)
        out += self._try(desktop_verifier.check_filled, ev)
        out += self._try(browser_verifier.check_browser, ev, self.state)
        return out

    def wanted(self, ev: Evidence, answer: str, text: str, words: list[Wanted], claude: list[dict] | None,
               waiting: bool) -> list[Fact]:
        """The folder and the name the user asked for.
        words: read_request(text), or [] for a correction (it also describes what went wrong)."""
        want = combine(text, words, claude)
        if not want:
            return []
        made = self.results(ev, answer)
        if not made and not ev.files and not ev.runs and not any(w.by == "words" for w in want):
            return []           # no files in this task: "what is on my Desktop?" only names a folder
        known = len(made)
        out = self._try(file_verifier.check_wanted, ev, want, made, waiting or ev.refused > 0)
        return out + self._try(self._formats, made[known:])         # files a command made in that folder
