"""Pictures of windows, made so that they show as little as possible before they go to Claude:

- only the window that is needed. Other windows that lie over it or next to it are painted grey.
- password fields, and private numbers that KIRO finds (the same patterns as for text), are painted black.
"""
import re
import time

from ..privacy import known
from ..privacy.redact import redact
from . import ocr, uia, unread, windows

GREY, BLACK = (128, 128, 128), (0, 0, 0)
LOOKS_LIKE = str.maketrans("OoQDIl|SsBZz", "000011155822")      # letters that the recognition takes for digits, and the other way round
SHORTCUT = re.compile(r"\s+(?:Ctrl|Strg|Alt|Shift|Umschalt|F\d{1,2})\b.*$", re.I)
LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ .\-]{0,3}){11,18}\d(?!\d)")
HARMLESS = re.compile(r"(?<![\d-])(?:\d{4}-\d\d-\d\d|\d\d?[./]\d\d?[./]\d{4}|\d\d?:\d\d(?::\d\d)?|\d{1,3}(?:[.,]\d{3})*[.,]\d\d)(?![\d-])")     # dates, times, amounts
ALL_ALIKE = re.compile(r"(?<![A-Za-z])[\dOoQDIl|SsBZzeaØø$&]{4}(?![A-Za-z])")        # four signs that can all be badly read digits


def grab(region: tuple):
    """What is on the screen in this rectangle."""
    import mss
    from PIL import Image
    left, top, right, bottom = region
    with mss.mss() as sct:
        shot = sct.grab({"left": left, "top": top, "width": max(1, right - left), "height": max(1, bottom - top)})
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


_screen = grab


def screens() -> list[tuple]:
    """The monitors as (left, top, right, bottom); number 0 is all of them together."""
    import mss
    with mss.mss() as sct:
        return [(m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"]) for m in sct.monitors]


def printed(hwnd: int):
    """The window draws itself into a picture. So nothing that lies over it can get into the picture, and it need not be in front.
    None when the program cannot do that (then the screen is used)."""
    import ctypes
    import threading

    import win32gui
    import win32ui
    from PIL import Image
    if windows.hangs(windows.root_of(hwnd)):
        return None
    full, b = win32gui.GetWindowRect(hwnd), windows.frame(hwnd)
    factor = windows.stretched(hwnd)                            # older programs draw small, and Windows enlarges them on a scaled screen
    w, h = round((full[2] - full[0]) / factor), round((full[3] - full[1]) / factor)
    if w < 2 or h < 2 or w * h > 80_000_000:
        return None
    out = []

    menu = windows.cls_of(hwnd) == "#32768"                     # an open menu leaves out its grey entries when it is asked to draw itself

    def work():
        windows.real_pixels()
        dc = win32gui.GetWindowDC(hwnd if menu else 0)
        try:
            screen = win32ui.CreateDCFromHandle(dc)
            memory, bitmap = screen.CreateCompatibleDC(), win32ui.CreateBitmap()
            bitmap.CreateCompatibleBitmap(screen, w, h)
            memory.SelectObject(bitmap)
            ok = memory.BitBlt((0, 0), (w, h), screen, (0, 0), 0xCC0020) is None if menu else \
                ctypes.windll.user32.PrintWindow(hwnd, memory.GetSafeHdc(), 2)                  # PW_RENDERFULLCONTENT
            info = bitmap.GetInfo()
            img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1).copy()
            win32gui.DeleteObject(bitmap.GetHandle())
            memory.DeleteDC()
            if ok:
                out.append(img)
        finally:
            win32gui.ReleaseDC(hwnd if menu else 0, dc)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(3)
    if not out:
        return None
    img = out[0] if factor == 1 else out[0].resize((full[2] - full[0], full[3] - full[1]), Image.BICUBIC)
    img = img.crop((b[0] - full[0], b[1] - full[1], b[2] - full[0], b[3] - full[1]))
    inner = img.crop((img.width // 20, img.height // 6, max(img.width // 20 + 1, img.width * 19 // 20), max(img.height // 6 + 1, img.height * 19 // 20)))
    low, high = zip(*inner.getextrema())
    return None if low == high and img.height > 60 else img         # all in one colour: the graphics card draws this one


def of_window(hwnd: int, grab=grab):
    """(picture, left, top) of a window with its menus and dialogs. Everything else is grey."""
    family = [h for h in windows.family(hwnd) if not windows.closed_to_kiro(h)]        # a password window over it stays grey
    if not family:
        raise ValueError("the window is not on the screen")
    if grab is _screen:
        got = _composed(family)
        if got:
            return got
    return _from_screen(family, grab)


def _composed(family: list[int]):
    from PIL import Image
    shots = []
    for h in family:
        if windows.see_through(h):
            continue
        img = printed(h)
        if img is None:
            return None
        shots.append((windows.frame(h), img))
    if not shots:
        return None
    left, top = min(b[0] for b, _ in shots), min(b[1] for b, _ in shots)
    out = Image.new("RGB", (max(b[2] for b, _ in shots) - left, max(b[3] for b, _ in shots) - top), GREY)
    for b, img in reversed(shots):                              # from the back to the front
        out.paste(img, (b[0] - left, b[1] - top))
    return out, left, top


def _alone(hwnd: int, boxes: list[tuple]):
    """The picture of only this window: a note or a dialog that lies over it must not lend its words to what is under it."""
    img = printed(hwnd)
    if img is not None:
        return img, *windows.frame(hwnd)[:2]
    for h in windows.family(hwnd):                              # this window cannot draw itself, so the screen is used: only where nothing lies over it
        if h == hwnd:
            break
        a = windows.frame(h)
        if any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for b in boxes):
            raise ValueError("another window lies over it")
    return of_window(hwnd)


def texts_at(hwnd: int, boxes: list[tuple], alone: bool = False) -> list[str]:
    """The text that the picture of a window shows in each of these rectangles (without a shortcut like Ctrl+S behind it)."""
    img, left, top = _alone(hwnd, boxes) if alone else of_window(hwnd)
    words = [w for line in ocr.read(img) for w in line.words]
    out = []
    for b in boxes:
        inside = [(r, t) for t, r in words if b[0] <= left + (r[0] + r[2]) / 2 < b[2] and b[1] <= top + (r[1] + r[3]) / 2 < b[3]]
        text = " ".join(t for _, t in sorted(inside)) or _faint(img, (b[0] - left, b[1] - top, b[2] - left, b[3] - top))
        out.append(SHORTCUT.sub("", text).strip())
    return out


def _faint(img, box: tuple) -> str:
    """Grey writing on grey: once more, larger and with more contrast."""
    from PIL import Image, ImageOps
    if box[2] - box[0] < 8 or box[3] - box[1] < 8:
        return ""
    part = ImageOps.autocontrast(img.crop(box).convert("L"), cutoff=1)
    part = ImageOps.expand(part.resize((part.width * 3, part.height * 3), Image.BICUBIC), 30, part.getpixel((1, 1))).convert("RGB")
    return " ".join(line.text for line in ocr.read(part))


def _from_screen(family: list[int], grab):
    from PIL import Image, ImageDraw
    boxes = [windows.frame(h) for h in family]
    everything = screens()[0]
    box = (max(everything[0], min(b[0] for b in boxes)), max(everything[1], min(b[1] for b in boxes)),
           min(everything[2], max(b[2] for b in boxes)), min(everything[3], max(b[3] for b in boxes)))
    if box[2] - box[0] < 2 or box[3] - box[1] < 2:
        raise ValueError("the window is not on the screen")
    img = grab(box)
    own = Image.new("L", img.size, 0)                           # 255 where the needed window can be seen
    draw = ImageDraw.Draw(own)
    for h in reversed(windows.visible()):                       # from the back to the front
        if windows.see_through(h):
            continue
        b = windows.frame(h)
        b = (b[0] - box[0], b[1] - box[1], b[2] - box[0] - 1, b[3] - box[1] - 1)
        if b[2] >= b[0] and b[3] >= b[1] and b[2] >= 0 and b[3] >= 0 and b[0] < img.width and b[1] < img.height:
            draw.rectangle(b, fill=255 if h in family else 0)
    grey = Image.new("RGB", img.size, GREY)
    return Image.composite(img, grey, own), box[0], box[1]


def private_lines(lines: list) -> list[tuple]:
    """[(rectangle, what it is)] of recognised text with private data. Stricter than for text: a wrong digit must not save a number."""
    out = []
    rows = {id(x): [x] for x in lines}
    for x in lines:                                             # 4111 1111   1111 1111 can be read as two lines next to each other
        same = sorted((y for y in lines if abs((y.rect[1] + y.rect[3]) - (x.rect[1] + x.rect[3])) < (x.rect[3] - x.rect[1])), key=lambda y: y.rect[0])
        rows[id(x)] = same
    done = set()
    for x in lines:
        for group in ([x], rows[id(x)]):
            text = "  ".join(y.text for y in group)
            kinds = redact(text)[1]
            if not kinds and _long_number(text):
                kinds = ["long number"]
            if kinds and not (len(group) > 1 and all(id(y) in done for y in group)):
                for y in group if len(group) > 1 and not redact(x.text)[1] and not _long_number(x.text) else [x]:
                    if id(y) not in done:
                        done.add(id(y))
                        out.append((y.rect, kinds[0]))
                break
    return out


def _long_number(text: str) -> bool:
    text = HARMLESS.sub(" / ", text)
    if LONG_NUMBER.search(text):
        return True
    if len(ALL_ALIKE.findall(text)) >= 4 and any(c.isdigit() for c in text):                # SSSS SSSS SSSS 4444
        return True
    if sum(c.isdigit() for c in text) < 9:
        return False
    text = re.sub(r"[A-Za-z|]+", lambda m: m.group().translate(LOOKS_LIKE) if len(m.group()) <= 2 else m.group(), text)
    # 3956832374184e46: a word that is mostly digits is a number, whatever the other signs were read as
    return bool(LONG_NUMBER.search(" ".join(re.sub(r"[^\W_]|[&$]", "0", w) if sum(c.isdigit() for c in w) * 2 > len(w) else w for w in text.split())))


def cover(img, hiding: bool = True, left: int = 0, top: int = 0, hwnd: int = 0, everywhere: bool = False):
    """(picture with private data painted over, what was found). Password fields are always covered, also on a picture of the whole screen
    (everywhere): there a window that does not answer in time is painted over completely."""
    from PIL import ImageDraw
    found, boxes = [], []
    seen, left_out = [], []
    if hiding and ocr.available():
        lines = ocr.read(img)
        seen = private_lines(lines)
        seen += [(b, "long number") for b in unread.rows(img, [r for x in lines for _, r in x.words])]
        for x in lines:                                         # a value that KIRO left out of the text of a window before
            if known.hide(x.text, hiding)[1]:
                left_out += [r for t, r in x.words if known.hide(t, hiding)[1]] or [x.rect]
    boxes += [b for b, _ in seen]
    found += [k for _, k in seen]
    fields, silent = _fields(windows.family(hwnd) if hwnd else [], hiding), []
    if everywhere:
        box = (left, top, left + img.width, top + img.height)
        fields, silent = _fields_on_screen([h for h in windows.visible() if _touch(windows.frame(h), box)], hiding)
    for n in fields:
        b = (n.rect[0] - left, n.rect[1] - top, n.rect[2] - left, n.rect[3] - top)
        if n.password or n.secret:
            boxes.append(b)
            found.append("password" if n.password else "private field")
        elif hiding and redact(f"{n.value}\n{n.name}")[1] and not any(_touch(b, s) for s in boxes):
            boxes.append(b)                                     # Windows knows the text, the recognition did not find it
            found += redact(f"{n.value}\n{n.name}")[1][:1]
    more = [b for b in left_out if not any(_touch(b, s) for s in boxes)]         # the others are covered already, with their field
    boxes += more
    found += [known.WHAT] * len(more)
    for b in silent:
        boxes.append((b[0] - left, b[1] - top, b[2] - left, b[3] - top))
        found.append("window that KIRO could not check")
    if boxes:
        img = img.copy()
        draw = ImageDraw.Draw(img)
        for b in boxes:
            draw.rectangle((b[0] - 3, b[1] - 3, b[2] + 3, b[3] + 3), fill=BLACK)
    return img, found


def _touch(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _fields(family: list[int], hiding: bool = True) -> list:
    from . import ui_tree
    out = []
    for h in family:
        if windows.closed_to_kiro(h):
            continue
        try:
            tree = uia.tree(h)
            cells = ui_tree.clean(tree, hiding)
            out += [n for n in (*tree.walk(), *cells) if (n.password or n.secret or n.value or n.kind == "Text") and n.size[0] > 0 and not n.offscreen]
        except uia.Gone:
            pass
    return out


def _fields_on_screen(family: list[int], hiding: bool = True, seconds: float = 12) -> tuple[list, list[tuple]]:
    """(fields that can be seen, frames of the windows that did not answer)"""
    end, fields, silent = time.monotonic() + seconds, [], []
    for h in family:
        if windows.closed_to_kiro(h) or windows.see_through(h) or windows.cls_of(h) in windows.NOT_A_WINDOW:
            continue
        b = windows.frame(h)
        seen = windows.seen_parts(h)
        if not seen:
            continue                                            # nothing of it can be seen
        if time.monotonic() > end or windows.hangs(h):
            silent.append(b)
            continue
        fields += [n for n in _fields([h], hiding) if any(_touch(n.rect, part) for part in seen)]
    return fields, silent


def said(found: list[str]) -> str:
    """'2 x card number, password'"""
    return ", ".join(f"{found.count(k)} x {k}" if found.count(k) > 1 else k for k in dict.fromkeys(found))


def cover_block(block: dict) -> tuple[dict, list[str]]:
    """The last check of every picture before it goes to Claude, whatever tool made it (a page, a file, a window)."""
    import base64
    import io

    from PIL import Image
    if not ocr.available():
        return block, []
    try:
        source = block["source"]
        img = Image.open(io.BytesIO(base64.standard_b64decode(source["data"])))
        kind = img.format or "PNG"
        new, found = cover(img.convert("RGB"))
        if not found:
            return block, []
        buf = io.BytesIO()
        new.save(buf, format=kind if kind in ("PNG", "JPEG") else "PNG")
        media = "image/jpeg" if kind == "JPEG" else "image/png"
        return {**block, "source": {**source, "media_type": media, "data": base64.standard_b64encode(buf.getvalue()).decode()}}, found
    except Exception:                                   # not readable as a picture: then the text filter is all there is
        return block, []
