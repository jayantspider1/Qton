"""KIRO's browser: which page is really open, did it answer, and what is really in the fields?"""
from urllib.parse import urlsplit

from .evidence import Evidence
from .facts import Fact


def _site(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _same_site(a: str, b: str) -> bool:
    a, b = _site(a), _site(b)
    return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def read_back(state: dict, tool: str, args: dict) -> dict:
    """Right after typing or choosing: read the field again from the page itself. Password fields are never read."""
    out = {"tool": tool, "ref": args.get("ref"), "want": str(args.get("text", args.get("option", ""))), "found": None,
           "label": ""}
    try:
        loc = state["pw_page"].locator(f'[data-kiro-ref="{int(args["ref"])}"]')
        if loc.count() == 1:
            out["label"] = loc.evaluate("e => (e.getAttribute('aria-label') || e.name || e.placeholder || e.id || '')"
                                        ".slice(0, 60)")
            out["found"] = loc.evaluate("e => e.type === 'password' ? null : e.tagName === 'SELECT' ? "
                                        "(e.selectedOptions[0] || {}).text || '' : 'value' in e ? e.value : e.innerText")
    except Exception:
        pass                    # the page moved on after typing (search boxes do that)
    return out


def check_browser(ev: Evidence, state: dict) -> list[Fact]:
    out = []
    for f in ev.fields:
        if f["found"] is None:
            continue
        want, found = " ".join(f["want"].split()), " ".join(f["found"].split())
        same = want == found or (f["tool"] == "browser_type" and want in found)
        out.append(Fact("field", f"Field '{f['label'] or f['ref']}'", "what KIRO entered",
                        "exactly that" if same else "nothing" if not found else "something else (the page may format it)",
                        True if same else None if found else False))
    page = state.get("pw_page")
    try:
        now = page.url if ev.page and page is not None and not page.is_closed() else ""
    except Exception:
        now = ""
    if not now:
        return out
    asked, status = ev.page["url"], ev.page["status"]
    if status and status >= 400 and _same_site(now, asked):
        out.append(Fact("web", "Web page", f"{asked[:200]} opens", f"the site answered with error {status}", False))
    elif _same_site(now, asked):
        out.append(Fact("web", "Web page", f"a page of {_site(asked)}",
                        now[:200] + (f" (answer {status})" if status else ""), True))
    else:
        out.append(Fact("web", "Web page", f"a page of {_site(asked)}", f"another site is open: {now[:200]}", None))
    return out
