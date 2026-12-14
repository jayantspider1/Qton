"""A step that cannot be taken back and may have worked is never done a second time by itself."""
import pytest

from kiro.tools.base import DONE, Answer, Cancelled, NotSure, Tool, ToolError, schema
from tests.test_learning_loop import FakeBrain, Harness, say

SHOP = {"window": "Shop", "exe": "shop.exe", "hwnd": 7, "label": "Send order", "kind": "Button"}


def tool(tool_name, /, **args):
    return "tool", tool_name, args


class Window:
    """A program with a button that sends something. It says only sometimes whether it worked."""

    def __init__(self, h, answers, facts=SHOP):
        self.sent, self.answers, self.facts = 0, list(answers), dict(facts)
        reg = h.orch.registry.tools
        for name in ("click_element", "press_keys", "mouse_click", "choose"):
            args = schema({"name": {"type": "string"}, "keys": {"type": "string"}, "x": {"type": "integer"}, "y": {"type": "integer"}, "entry": {"type": "string"}}, [])
            reg[name] = Tool(name, "x", args, self.press, lambda ctx, **k: dict(self.facts))
        for name in ("read_window", "browser_read"):
            reg[name] = Tool(name, "x", schema({}, []), lambda ctx: "the window", lambda ctx: {"exe": self.facts["exe"], "hwnd": 7})

    def press(self, ctx, **k):
        answer = self.answers.pop(0)
        if not isinstance(answer, (ToolError, Cancelled)) or isinstance(answer, NotSure):
            self.sent += 1
        if isinstance(answer, Exception):
            raise answer
        return Answer(answer, DONE)


def play(tmp_path, settings, policy, answers, steps, facts=SHOP, approve=True):
    h = Harness(tmp_path, settings, policy, FakeBrain([[*steps, say("ok")]]), approve=approve)
    w = Window(h, answers, facts)
    h.orch.run_task("Send the order")
    return h, w, [(name, ok, str(text)) for name, ok, text in h.orch.brain.results]


UNSURE = NotSure("pressed, but nothing changed")


@pytest.mark.parametrize("again", [tool("click_element", name="Send order"), tool("press_keys", keys="enter"), tool("mouse_click", x=5, y=5)])
def test_an_unsure_step_is_held_until_kiro_looked(tmp_path, settings, policy, again):
    """Every way leads to the same button, so every way is held."""
    h, w, r = play(tmp_path, settings, policy, [UNSURE], [tool("click_element", name="Send order"), again])
    assert w.sent == 1 and len(h.approvals) == 1
    assert "NOT SURE" in r[0][2] and "NOT DONE" in r[1][2] and not r[1][1]


def test_after_looking_you_are_asked_with_a_warning(tmp_path, settings, policy):
    h, w, r = play(tmp_path, settings, policy, [UNSURE, "Done."], [tool("click_element", name="Send order"), tool("read_window"), tool("click_element", name="Send order")])
    assert w.sent == 2 and len(h.approvals) == 2
    assert "NOT CERTAIN" in h.approvals[1]["reason"] and not h.approvals[1]["can_grant"]


def test_looking_somewhere_else_does_not_count(tmp_path, settings, policy):
    h, w, r = play(tmp_path, settings, policy, [UNSURE], [tool("click_element", name="Send order"), tool("browser_read"), tool("click_element", name="Send order")],
                   facts={**SHOP, "exe": "other.exe"})
    assert w.sent == 1 or "NOT DONE" in r[2][2]


def test_your_no_ends_it(tmp_path, settings, policy):
    h, w, r = play(tmp_path, settings, policy, [], [tool("click_element", name="Send order")], approve=False)
    assert w.sent == 0 and "declined" in r[0][2]


def test_a_second_time_after_success_is_pointed_out(tmp_path, settings, policy):
    h, w, r = play(tmp_path, settings, policy, ["Done.", "Done."], [tool("click_element", name="Send order"), tool("click_element", name="Send order")])
    assert len(h.approvals) == 2 and "already pressed this" in h.approvals[1]["reason"]


def test_a_failed_step_may_be_tried_again(tmp_path, settings, policy):
    """failed means: nothing was sent."""
    h, w, r = play(tmp_path, settings, policy, [ToolError("The button is grey."), "Done."], [tool("click_element", name="Send order"), tool("click_element", name="Send order")])
    assert w.sent == 1 and r[1][1]


def test_the_doubt_survives_the_task(tmp_path, settings, policy):
    h = Harness(tmp_path, settings, policy, FakeBrain([[tool("click_element", name="Send order"), say("not sure")], [tool("click_element", name="Send order"), say("ok")]]))
    w = Window(h, [UNSURE, "Done."])
    h.orch.run_task("Send the order")
    h.orch.run_task("Send it please")
    assert w.sent == 1 and "NOT DONE" in str(h.orch.brain.results[1][2])


def test_a_crash_in_the_middle_is_unsure(tmp_path, settings, policy):
    h, w, r = play(tmp_path, settings, policy, [OSError("broken")], [tool("click_element", name="Send order"), tool("click_element", name="Send order")])
    assert "NOT SURE" in r[0][2] and "NOT DONE" in r[1][2] and w.sent == 1


def test_harmless_steps_are_free(tmp_path, settings, policy):
    facts = {**SHOP, "label": "Next page"}
    h, w, r = play(tmp_path, settings, policy, [UNSURE, "Done."], [tool("click_element", name="Next page"), tool("click_element", name="Next page")], facts=facts)
    assert w.sent == 2


@pytest.mark.parametrize("answer,status", [("Done.", "done"), (ToolError("grey"), "failed"), (UNSURE, "unknown"), (Cancelled("Stopped by the user."), "cancelled")])
def test_the_four_results_are_written_down(tmp_path, settings, policy, answer, status):
    h, w, r = play(tmp_path, settings, policy, [answer], [tool("click_element", name="Next page")], facts={**SHOP, "label": "Next page"})
    ends = [d for d in h.kinds("tool") if d.get("phase") == "end"]
    assert ends[0]["status"] == status
    assert status in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
