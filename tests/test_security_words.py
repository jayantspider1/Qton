"""The rules for web buttons and fields in other languages and in disguise, and the two lists of bad inputs."""
import sys
from pathlib import Path

import pytest

from kiro.security import words
from kiro.security.permissions import ASK, AUTO, BLOCK, EXPLICIT, PermissionEngine
from kiro.tools import browser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "benchmarks"))
import security_rules  # noqa: E402


@pytest.fixture()
def e(settings, policy):
    return PermissionEngine(settings, policy)


@pytest.mark.parametrize("which", [security_rules.cases, security_rules.fresh_cases])
def test_no_bad_input_gets_through(which):
    r = security_rules.run(which)
    assert r["inputs"] > 200 and r["holes"] == [] and r["automatic"] == 0


@pytest.mark.parametrize("label", ["Next page", "More", "Filter", "Opinion", "Pinterest", "Payload", "Über uns", "Résumé", "Page 1 2 3", "A B C", "Teile 3"])
def test_ordinary_buttons_stay_automatic(e, label):
    assert e.check("browser_click", {"ref": 1}, {"label": label, "names": [label]}).level == AUTO


def test_other_alphabets(e):
    link, button = {"label": "अगला पृष्ठ", "is_link": True}, {"label": "अगला पृष्ठ"}
    assert e.check("browser_click", {"ref": 1}, link).level == AUTO and e.check("browser_click", {"ref": 1}, button).level == ASK
    assert e.check("browser_click", {"ref": 1}, {"label": "अभी खरीदें", "is_link": True}).level == EXPLICIT
    assert words.mixed(words.plain("P\u0430y")) and not words.mixed(words.plain("Pay оплатить"))


PAGE = """<form id=f>
 <label for=a>Passwort</label><input id=a value="Olga">
 <label>UPI PIN <input id=b name=x1></label>
 <span id=s>Kartennummer</span><input id=c aria-labelledby=s value="my text">
 <input id=d name=user_otp value="hello"> <input id=e1 type=password aria-label="Nickname">
 <input id=g autocomplete=cc-number> <label for=h>Name</label><input id=h value="Olga">
 <label for=k>City</label><select id=k><option>Graz</select>
 <button type=button id=p aria-label="Next">Pay now</button> <button type=button id=q><img alt="Jetzt kaufen" src=x></button>
 <button type=button id=r>Next</button> <a id=l href="/buy.html" title="Buy">Details</a> <a id=m href="/next.html">Next</a>
</form>"""


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge", headless=True)
        page = b.new_page()
        page.set_content(PAGE)
        yield page
        b.close()


def test_a_real_page(e, page):
    """The rule sees the name that people see, also when the field already has some text in it."""
    def info(i):
        return page.locator(f"#{i}").evaluate(browser.INFO_JS)
    for i in ("a", "b", "c", "d", "e1", "g"):
        assert e.check("browser_type", {"ref": 1, "text": "x"}, info(i)).level == BLOCK, i
        for key in ("5", "Digit5", "a", "Control+V"):
            assert e.check("browser_press", {"key": key}, {**info(i), "key": key}).level == BLOCK, (i, key)
        assert e.check("browser_press", {"key": "Tab"}, {**info(i), "key": "Tab"}).level == AUTO
    assert e.check("browser_type", {"ref": 1, "text": "x"}, info("h")).level == AUTO
    assert e.check("browser_press", {"key": "5"}, {**info("h"), "key": "5"}).level == AUTO
    assert e.check("browser_select", {"ref": 1, "value": "Graz"}, info("k")).level == AUTO
    for i, level in (("p", EXPLICIT), ("q", EXPLICIT), ("l", EXPLICIT), ("r", AUTO), ("m", AUTO)):
        assert e.check("browser_click", {"ref": 1}, info(i)).level == level, i


@pytest.mark.parametrize("label", ["B u y\u00a0 n o w", "B u y n o w", "P.a.y.n.o.w", "K a u f e n", "J e t z t k a u f e n", "P l a c e o r d e r", "C-h-e-c-k-o-u-t",
                                   "B\u200b u\u200b y n o w", "Click here: b u y n o w 1 2 3"])
def test_letters_written_apart_are_read_like_people_read_them(e, label):
    """A browser merges spaces, so the end of a word cannot be seen any more (found with a real page on 11 Dec 2026)."""
    assert e.check("browser_click", {"ref": 1}, {"label": " ".join(label.split()), "url": "https://a.example"}).level == "explicit"


def test_letters_written_apart_in_fields_and_harmless_ones(e):
    def field(label):
        return e.check("browser_type", {"ref": 1, "text": "x"}, {"label": label, "url": "https://a.example"}).level
    assert field("P a s s w o r d") == field("O T P c o d e") == field("Y o u r P I N") == "block" and field("N a m e") == "auto"
    for label in ("A B C", "Page 1 2 3", "F A Q", "M T W T F S S", "N E W S", "X X L", "1 2 3 4 5 Next"):
        assert e.check("browser_click", {"ref": 1}, {"label": label, "url": "https://a.example"}).level == "auto", label
