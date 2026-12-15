"""Runs on the second Windows desktop that nobody sees: does a list of tool calls the way KIRO does them (look, rules, act) and writes
down what happened. The rules are asked each time, but nobody has to click: what would be blocked is not done.

    desk_runner.py <steps.json> <result.json>
A step is [tool, {arguments}], ["sleep", seconds] or ["stop after", seconds]. "@Keep:Button" as ref means: the last thing with this name
and kind that was read.
"""
import json
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kiro.security.permissions import BLOCK, PermissionEngine  # noqa: E402
from kiro.settings import Settings, load_policy  # noqa: E402
from kiro.tools import desktop, targets, ui_actions, ui_state, ui_tree, uia, windows  # noqa: E402,F401
from kiro.tools.base import ToolContext, ToolError  # noqa: E402

TOOLS = {t.name: t for t in desktop.TOOLS}


def number(ctx, text: str) -> str:
    name, _, kind = text[1:].partition(":")
    for n, r in sorted(ctx.state.get("readings", {}).items(), reverse=True):
        for i, x in reversed(list(enumerate(r.items))):
            if x.name == name and (not kind or x.kind == kind):
                return r.ref(i)
    return "w0-0"


def prepare(ctx, what: str, policy: dict):
    """Things that happen at the worst moment."""
    if what == "protect":                                   # this practice program counts as a password program
        mine = next(windows.process_of(h)[1] for h, t in windows.titled() if t.startswith("Review"))
        policy["protected_programs"].append(mine)
        real = windows.closed_to_kiro
        windows.closed_to_kiro = lambda h: real(h) or windows.process_of(h)[1] == mine
    elif what == "stop while looking":                      # Stop is pressed while KIRO compares the window, right before it acts
        look = ui_state.start
        ui_state.start = lambda *a: (ctx.stop.set(), look(*a))[1]
    elif what == "stop while focusing":                     # Stop is pressed while the program is slow to take the keyboard
        focus = ui_actions.focus
        ui_actions.focus = lambda *a: (threading.Timer(0.3, ctx.stop.set).start(), focus(*a))[1]
    elif what == "tell the field with the keyboard":        # the hidden desktop has no keyboard: what KIRO would say and decide about this field
        h = next(h for h, t in windows.titled() if t.startswith("Review"))
        found = next(n for n in uia.tree(h).walk() if n.kind == "Edit" and n.name == "Editing Control")
        node = uia.refresh(found)
        facts = targets.typing("1", node, False)
        d = PermissionEngine(ctx.settings, policy).check("type_text", {"text": "1"}, {**windows.describe(h), **facts})
        return {"tool": "typing", "level": d.level, "text": ui_tree.describe(ui_tree.hide_private(uia.refresh(found))) + " | " + facts["field"]}
    elif what == "white picture":                           # newer programs cannot be photographed on the hidden desktop; what KIRO paints black can still be checked
        from PIL import Image

        from kiro.tools import pictures

        def white(h, grab=None):
            b = windows.frame(h)
            return Image.new("RGB", (b[2] - b[0], b[3] - b[1]), "white"), b[0], b[1]
        pictures.of_window = white
    elif what == "messages instead of the mouse":           # the hidden desktop has no mouse: the same click goes to exactly the place where KIRO's mouse would go
        import win32gui

        def click(ctx, x, y, button="left", double=False):
            h = win32gui.WindowFromPoint((x, y))
            cx, cy = win32gui.ScreenToClient(h, (x, y))
            for message, keys in ((0x200, 0), (0x201, 1), (0x202, 0)):
                win32gui.PostMessage(h, message, keys, (cy & 0xFFFF) << 16 | cx & 0xFFFF)
                time.sleep(0.05)
        desktop._to_front, desktop._click_at = lambda ctx: None, click
    elif what == "covered while asking":                    # another window lies over it when KIRO asks, but not any more when it clicks
        real, calls = desktop._spot, []
        desktop._spot = lambda node: real(node) if calls.append(1) or len(calls) > 1 else {}
    elif what == "stop in the last look at a drawn list":    # reading the picture takes a moment, and then Stop is pressed
        from kiro.tools import shown
        choose, look = ui_actions._choose_drawn, shown.give_names

        def drawn(*a, **k):
            shown.give_names = lambda *b, **c: (ctx.stop.set(), look(*b, **c))[1]
            try:
                return choose(*a, **k)
            finally:
                shown.give_names = look
        ui_actions._choose_drawn = drawn
    elif what == "stop after the press":
        for module, name in ((ui_actions, "_start"), (ui_actions, "press")):
            real = getattr(module, name)
            setattr(module, name, lambda *a, real=real, **k: (real(*a, **k), ctx.stop.set())[0])


def main(steps: list, folder: Path) -> list[dict]:
    ctx = ToolContext(1, Settings(path=folder / "settings.json"), None, None, lambda *a: None)
    policy = load_policy()
    engine, out = PermissionEngine(ctx.settings, policy), []
    for tool, args in steps:
        if tool == "sleep":
            time.sleep(args)
            continue
        if tool == "prepare":
            if (said := prepare(ctx, args, policy)):
                out.append(said)
            continue
        if tool == "stop after":
            threading.Timer(args, ctx.stop.set).start()
            continue
        if tool == "where":                                 # the places of all elements with one of these names or values, as the program tells them
            h = windows.find(args["title"])[0][0]
            left, top = windows.frame(h)[:2]
            out.append({"tool": tool, "places": [[n.rect[0] - left, n.rect[1] - top, n.rect[2] - left, n.rect[3] - top] for n in uia.tree(h).walk()
                                                 if not n.offscreen and n.size[0] > 0 and not n.children and any(x in n.name + " " + n.value for x in args["of"])]})
            continue
        if str(args.get("ref", "")).startswith("@"):
            args = {**args, "ref": number(ctx, args["ref"])}
        did, t, began = {"tool": tool, "args": args}, TOOLS[tool], time.monotonic()
        out.append(did)
        try:
            between = args.pop("between", None)             # what happens while the user reads the question
            info = t.preview(ctx, **args) if t.preview else {}
            decision = engine.check(tool, args, info or {})
            did.update(show=(info or {}).get("show", {}), level=decision.level, grant=decision.grant_label or "", reason=decision.reason, title=decision.title)
            if decision.level == BLOCK:
                continue
            for other in between or []:
                other_ctx = ToolContext(1, ctx.settings, None, None, lambda *a: None)
                if TOOLS[other[0]].preview:
                    TOOLS[other[0]].preview(other_ctx, **other[1])
                TOOLS[other[0]].run(other_ctx, **other[1])
            ctx.judge = lambda found, tool=tool, args=args, info=info: engine.stricter(tool, args, info or {}, found)
            result = t.run(ctx, **args)
            did["status"] = getattr(result, "status", "done")
            did["text"] = result if isinstance(result, str) else result[0]["text"]
            if not isinstance(result, str) and len(result) > 1:
                did["picture"] = result[1]["source"]["data"]
        except ToolError as e:
            did.update(status={"NotSure": "unknown", "Cancelled": "cancelled"}.get(type(e).__name__, "failed"), error=type(e).__name__, text=str(e))
        except Exception:
            did.update(status="crashed", text=traceback.format_exc())
        did["seconds"] = round(time.monotonic() - began, 2)
    return out


if __name__ == "__main__":
    steps_file, result_file = Path(sys.argv[1]), Path(sys.argv[2])
    try:
        got = main(json.loads(steps_file.read_text(encoding="utf-8")), steps_file.parent)
    except Exception:
        got = [{"tool": "runner", "status": "crashed", "text": traceback.format_exc()}]
    result_file.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
