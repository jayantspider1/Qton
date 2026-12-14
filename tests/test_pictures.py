"""What a picture shows before it goes to Claude: only the needed window, and private data painted black."""
import base64
import io

import pytest
from desk import show, use
from PIL import Image, ImageDraw, ImageFont

from kiro.tools import desktop, ocr, pictures, windows
from kiro.tools.base import ToolContext, ToolError
from kiro.tools.ocr import Line

needs_reading = pytest.mark.skipif(not ocr.available(), reason="Windows' text recognition is not there")


def page(*lines, size=24, width=900):
    img = Image.new("RGB", (width, 30 + 60 * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("segoeui.ttf", size)
    for i, text in enumerate(lines):
        draw.text((20, 15 + 60 * i), text, fill="black", font=font)
    return img


def black(img, row):
    part = img.crop((20, 15 + 60 * row, 500, 45 + 60 * row)).convert("L")
    return part.histogram()[0] / (part.width * part.height)


def block_of(img, kind="PNG"):
    buf = io.BytesIO()
    img.save(buf, format=kind)
    return {"type": "image", "source": {"type": "base64", "media_type": f"image/{kind.lower()}", "data": base64.b64encode(buf.getvalue()).decode()}}


def text_of(block):
    return " ".join(x.text for x in ocr.read(Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))).convert("RGB")))


@needs_reading
@pytest.mark.parametrize("secret", ["Card 4111 1111 1111 1111", "Card 5500-0000-0000-0004", "password: Tiger!42moon", "Your verification code is 482913", "Aadhaar 2341 2341 2346",
                                    "sk-ant-api03-Zk4Lm9Qw2Xc7Vb5Nn1Pq"])
def test_private_data_in_pictures_is_painted_over(secret):
    new, found = pictures.cover(page("Invoice for May", secret, "Order 4711 of 3 May 2026"))
    assert found and black(new, 1) > 0.4
    assert black(new, 0) < 0.3 and black(new, 2) < 0.3                      # the rest stays readable


@needs_reading
@pytest.mark.parametrize("size", [14, 20, 32])
@pytest.mark.parametrize("number", ["4111 1111 1111 1111", "4111111111111111", "5555-5555-5555-4444", "3743 9150 0080 6369", "4184 0110 7043 4193"])
def test_numbers_that_the_recognition_reads_badly_or_not_at_all(number, size):
    """Windows leaves out 4111 1111 1111 1111 completely, so its digits are found by their shape."""
    new, found = pictures.cover(page("Name Anna Berg", f"Card {number}", "Garden road 4", size=size))
    assert found and not [x for x in ocr.read(new) if sum(c.isdigit() for c in x.text) > 4]


@needs_reading
def test_ordinary_text_is_not_covered():
    img = page("Invoice 4711, 12 March 2026", "Total 1,240.50 euro", "Phone list, page 3 of 12", "Room 417, floor 2")
    new, found = pictures.cover(img)
    assert not found and new is img
    assert pictures.cover(page("Card 4111 1111 1111 1111"), hiding=False)[1] == []          # you said: show it in this task


@pytest.mark.parametrize("text,private", [
    ("4111 1111 1111 1112", True),                       # a wrong last digit: for a picture that may be a reading mistake
    ("4l11 11I1 1111 1111", True), ("41 11 1111 1111 1111", True), ("4111.1111.1111.1111", True), ("Order 4711", False), ("2026-12-12 12:30", False), ("12 34 56", False),
    ("Total 1 240 300 euro", False)])
def test_long_numbers_count_also_when_a_digit_was_read_wrongly(text, private):
    assert bool(pictures.private_lines([Line(text, (0, 0, 200, 20), [])])) is private


def test_a_number_that_was_read_as_two_lines():
    a, b = Line("4111 1111", (0, 0, 100, 20), []), Line("1111 1111", (110, 1, 210, 21), [])
    assert {r for r, _ in pictures.private_lines([a, b])} == {a.rect, b.rect}
    assert not pictures.private_lines([a, Line("1111 1111", (0, 60, 100, 80), [])])         # not in the same row


@needs_reading
@pytest.mark.parametrize("kind", ["PNG", "JPEG"])
def test_every_picture_is_checked_before_it_goes_to_claude(kind):
    """Also pictures from web pages and from files, whatever tool made them."""
    new, found = pictures.cover_block(block_of(page("My card", "4111 1111 1111 1111"), kind))
    assert found in (["card number"], ["long number"]) and "4111" not in text_of(new) and "My card" in text_of(new)
    assert new["source"]["media_type"] == f"image/{kind.lower()}"
    plain = block_of(page("My garden"))
    assert pictures.cover_block(plain) == (plain, [])
    broken = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}
    assert pictures.cover_block(broken) == (broken, [])


def test_other_windows_are_grey(monkeypatch):
    """When the screen has to be used: what lies over the window or next to it is not in the picture."""
    frames = {1: (100, 100, 500, 400), 2: (300, 200, 900, 600), 3: (0, 0, 1000, 800), 4: (120, 120, 200, 160)}
    monkeypatch.setattr(windows, "family", lambda h: [4, 1])
    monkeypatch.setattr(windows, "visible", lambda: [4, 2, 1, 3])                           # from the front to the back
    monkeypatch.setattr(windows, "frame", lambda h: frames[h])
    monkeypatch.setattr(windows, "see_through", lambda h: False)
    monkeypatch.setattr(pictures, "screens", lambda: [(0, 0, 1000, 800)])
    img, left, top = pictures.of_window(1, grab=lambda box: Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "red"))
    assert (left, top, *img.size) == (100, 100, 400, 300)
    assert img.getpixel((10, 10)) == (255, 0, 0) and img.getpixel((50, 40)) == (255, 0, 0)  # the window and its own dialog
    assert img.getpixel((250, 150)) == pictures.GREY                                        # window 2 lies over it


@pytest.mark.parametrize("size,scale", [((800, 600), 1.0), ((2560, 1440), 0.5), ((3840, 2160), 1 / 3), ((1920, 1080), 2 / 3)])
def test_spots_of_a_smaller_picture(size, scale, settings):
    """A spot in the picture leads to the same spot on the screen, also when the picture was made smaller or the monitor is left of the first one."""
    ctx = ToolContext(1, settings, None, None, lambda k, d: None)
    for left, top in ((0, 0), (-1920, 0), (3840, -200)):
        ctx.state["screen_map"] = (left, top, scale, *size, 0, ())
        x, y = desktop._screen_point(ctx, round(size[0] * scale / 2), round(size[1] * scale / 4))
        assert abs(x - (left + size[0] / 2)) <= 1 / scale and abs(y - (top + size[1] / 4)) <= 1 / scale
        with pytest.raises(ToolError, match="not in the last screenshot"):
            desktop._screen_point(ctx, round(size[0] * scale) + 5, 5)


def test_old_pictures_do_not_count(settings, monkeypatch):
    ctx = ToolContext(1, settings, None, None, lambda k, d: None)
    with pytest.raises(ToolError, match="screenshot first"):
        desktop._screen_point(ctx, 5, 5)
    monkeypatch.setattr(windows, "is_open", lambda h: True)
    monkeypatch.setattr(windows, "frame", lambda h: (10, 10, 110, 110))
    ctx.state["screen_map"] = (0, 0, 1.0, 100, 100, 7, (0, 0, 100, 100))
    with pytest.raises(ToolError, match="moved, resized or closed"):
        desktop._screen_point(ctx, 5, 5)


# ---------- the lock screen ----------
def test_no_keys_and_clicks_while_the_pc_is_locked(settings, monkeypatch):
    """Found on 12 Dec 2026: a test key went to Windows' lock screen."""
    import pyautogui
    sent = []
    for name in ("click", "hotkey", "scroll", "moveTo", "write", "press"):
        monkeypatch.setattr(pyautogui, name, lambda *a, _n=name, **k: sent.append(_n))
    monkeypatch.setattr(windows, "screen_locked", lambda: True)
    monkeypatch.setattr(windows, "is_open", lambda h: True)
    monkeypatch.setattr(windows, "belongs", lambda a, b: True)
    monkeypatch.setattr(windows, "at_point", lambda x, y: 7)
    ctx = ToolContext(1, settings, None, None, lambda k, d: None)
    ctx.state.update(approved_window=7, screen_map=(0, 0, 1.0, 100, 100, 0, ()))
    for work in (lambda: desktop.press_keys(ctx, "esc"), lambda: desktop.press_keys(ctx, "win+r"), lambda: desktop._type(ctx, "hello", None), lambda: desktop._click_at(ctx, 5, 5, "left", False),
                 lambda: desktop.scroll(ctx, 3), lambda: desktop._to_front(ctx)):
        with pytest.raises(ToolError, match="locked"):
            work()
    with pytest.raises(ToolError, match="locked"):
        desktop.take_screenshot(ctx, whole_screen=True)
    assert sent == []


@pytest.mark.parametrize("exe", ["LockApp.exe", "logonui.exe", "consent.exe"])
def test_windows_own_screens_count_as_locked(exe, monkeypatch):
    monkeypatch.setattr(windows, "foreground", lambda: 1)
    monkeypatch.setattr(windows, "process_of", lambda h: (1, exe.lower()))
    assert windows.screen_locked()


# ---------- with a real window ----------
@needs_reading
def test_picture_of_a_real_window(tmp_path):
    out, _ = use(tmp_path, ["shop", "bar"], [["take_screenshot", {"window_title": "Practice Shop"}], ["read_window", {"title": "Practice Shop"}]])
    assert out[0]["status"] == "done", show(out)
    img = Image.open(io.BytesIO(base64.b64decode(out[0]["picture"]))).convert("RGB")
    seen = " ".join(x.text for x in ocr.read(img))
    assert "Blue mug" in seen and "4711" in seen and "4111" not in seen.replace(" ", "")
    assert "Next page" in seen and "Page 1" not in seen                                     # the other window is not in it
    assert "painted private data black" in out[0]["text"] and "password" in out[0]["text"] and "number" in out[0]["text"]


# ---------- other screens ----------
@needs_reading
@pytest.mark.parametrize("scaling", [1.0, 1.25, 1.5, 2.0])
@pytest.mark.parametrize("colours", [("black", "#f2f2f2"), ("#e8e8e8", "#202020"), ("#9a9a9a", "#f2f2f2")])
def test_a_drawn_menu_at_every_scaling(scaling, colours, monkeypatch):
    """This PC has one screen with 150%. Other scalings are drawn here as Windows draws them: letters and rows in that size. Dark and grey too."""
    names = ["Count words", "Count letters", "Sort by date", "Print preview"]
    row, font = round(22 * scaling), ImageFont.truetype("segoeui.ttf", round(12 * scaling))
    img = Image.new("RGB", (round(220 * scaling), row * len(names)), colours[1])
    draw = ImageDraw.Draw(img)
    for i, text in enumerate(names):
        draw.text((round(30 * scaling), i * row + round(2 * scaling)), text, fill=colours[0], font=font)
        draw.text((round(160 * scaling), i * row + round(2 * scaling)), "Ctrl+W", fill=colours[0], font=font)
    monkeypatch.setattr(pictures, "of_window", lambda h: (img, -1200, 340))             # on a second screen to the left
    boxes = [(-1200, 340 + i * row, -1200 + img.width, 340 + (i + 1) * row) for i in range(len(names))]
    assert pictures.texts_at(1, boxes) == names


@pytest.mark.parametrize("own,screen,factor", [(96, 96, 1), (96, 120, 1.25), (96, 144, 1.5), (96, 192, 2), (144, 144, 1), (120, 192, 1.6), (0, 144, 1)])
def test_how_much_windows_enlarges_an_older_program(own, screen, factor, monkeypatch):
    class Shcore:
        @staticmethod
        def GetDpiForMonitor(m, kind, x, y):
            x._obj.value = screen
    windows.real_pixels()
    monkeypatch.setattr(windows.ctypes, "windll", type("W", (), {"user32": type("U", (), {"MonitorFromWindow": type("F", (), {"__call__": lambda s, h, n: 1})(), "GetDpiForWindow": staticmethod(lambda h: own)})(),
                                                                "shcore": Shcore})())
    assert windows.stretched(5) == pytest.approx(factor)
