"""One thing Python looked up on the PC after a task."""
from dataclasses import asdict, dataclass


@dataclass
class Fact:
    kind: str                   # file | content | place | name | format | code | run | app | text | web | field
    subject: str                # what was looked at
    expected: str
    found: str
    passed: bool | None         # True, False, or None = could not be decided (only a hint for Claude)

    def as_dict(self) -> dict:
        return asdict(self)

    def line(self) -> str:
        mark = {True: "PASSED", False: "FAILED", None: "NOT DECIDED"}[self.passed]
        return f"{mark}: {self.subject}: expected {self.expected}; found {self.found}"


def problem_text(f: Fact) -> str:
    return f"Checked on the PC: {f.subject}: expected {f.expected}, but found {f.found}"
