"""Reads the text in a picture with the text recognition that is part of Windows. It runs on this PC; nothing is sent anywhere.

It makes mistakes, mostly with small or pale letters. So a click on recognised text always asks you, and covering private data in
pictures (pictures.py) is a help, not a guarantee.
"""
import threading
from dataclasses import dataclass

_engine: dict = {}


@dataclass
class Line:
    text: str
    rect: tuple             # left, top, right, bottom in the picture
    words: list             # [(text, rect)]


def _in_thread(work, seconds: float):
    """Windows' recognition does not work in a thread that has a window, so it gets its own."""
    out = {}

    def run():
        try:
            out["value"] = work()
        except Exception as e:
            out["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if "value" not in out:
        raise RuntimeError(str(out.get("error") or "the text recognition did not answer in time"))
    return out["value"]


def _start():
    if "engine" not in _engine:
        from winrt.windows.media.ocr import OcrEngine
        _engine["engine"] = OcrEngine.try_create_from_user_profile_languages()
        _engine["largest"] = OcrEngine.max_image_dimension
    return _engine["engine"]


def available() -> bool:
    """False when the add-on is missing or Windows has no recognition for your languages."""
    if "works" not in _engine:
        try:
            _engine["works"] = _in_thread(_start, 10) is not None
        except Exception:
            _engine["works"] = False
    return _engine["works"]


def read(img) -> list[Line]:
    """The lines of text in a picture (PIL). Raises RuntimeError when it cannot be read."""
    if not available():
        raise RuntimeError("Windows has no text recognition for the languages of this PC")
    scale = 2 if max(img.size) * 2 <= min(_engine["largest"], 6000) else 1             # small letters are read better twice as large
    scale = min(scale, _engine["largest"] / max(img.size))
    big = img if scale == 1 else img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), 1)

    def work():
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter
        rgba = big.convert("RGBA")
        w = DataWriter()
        w.write_bytes(rgba.tobytes("raw", "BGRA"))
        bitmap = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8, rgba.width, rgba.height)
        out = []
        for line in _start().recognize_async(bitmap).get().lines:
            words = []
            for x in line.words:
                r = x.bounding_rect
                words.append((x.text, tuple(round(v / scale) for v in (r.x, r.y, r.x + r.width, r.y + r.height))))
            if words:
                boxes = [b for _, b in words]
                out.append(Line(line.text, (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)), words))
        return out
    return _in_thread(work, 20)
