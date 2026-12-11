"""preview_file shows local files safely. Uses the installed Edge (invisible) and Windows' PDF component."""
import base64
import http.server
import io
import threading

import pytest
from PIL import Image

from kiro.security.permissions import ASK, AUTO, BLOCK, PermissionEngine
from kiro.tools import browser, preview
from kiro.tools.base import ToolContext, ToolError


@pytest.fixture(scope="module")
def state():
    st = {}
    yield st
    browser.close_all(st)


@pytest.fixture()
def ctx(settings, policy, state):
    return ToolContext(1, settings, None, None, lambda k, d: None, state=state,
                       hidden=PermissionEngine(settings, policy).hidden)


def look(result):
    img = Image.open(io.BytesIO(base64.b64decode(result[1]["source"]["data"]))).convert("RGB")
    return img, {c for _, c in img.getcolors(1 << 24)}, result[0]["text"]


def test_svg(ctx, tmp_path):
    f = tmp_path / "flag.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200">'
                 '<rect width="150" height="200" fill="#ff0000"/><rect x="150" width="150" height="200" fill="#0000ff"/></svg>',
                 encoding="utf-8")
    img, colors, note = look(preview.preview_file(ctx, str(f)))
    assert img.size == (300, 200) and {(255, 0, 0), (0, 0, 255)} <= colors and "300x200" in note
    f.write_text("<svg><broken", encoding="utf-8")
    with pytest.raises(ToolError, match="error"):
        preview.preview_file(ctx, str(f))


def test_html_has_no_scripts_no_internet_no_other_files(ctx, tmp_path):
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    page = tmp_path / "site" / "page 1.html"
    page.parent.mkdir()
    (page.parent / "style.css").write_text("body{background:#00ff00;margin:0}", encoding="utf-8")
    Image.new("RGB", (50, 50), "red").save(page.parent / "red.png")
    Image.new("RGB", (50, 50), (1, 2, 3)).save(tmp_path / "private.png")
    private = (tmp_path / "private.png").as_uri()
    page.write_text(
        "<link rel=stylesheet href=style.css><img src=red.png>"
        f"<img src='{private}'><img src='../private.png'><img src='http://127.0.0.1:{port}/leak.png'>"
        f"<iframe src='http://127.0.0.1:{port}/frame'></iframe>"
        "<script>document.body.style.background='#0000ff'; fetch('http://127.0.0.1:%d/js')</script>" % port,
        encoding="utf-8")
    try:
        _, colors, note = look(preview.preview_file(ctx, str(page)))
    finally:
        srv.shutdown()
    assert (0, 255, 0) in colors and (255, 0, 0) in colors          # its own style and picture are shown
    assert (0, 0, 255) not in colors, "scripts must be off"
    assert (1, 2, 3) not in colors, "files outside the page's folder must not load"
    assert hits == [], "no request may leave the preview"
    assert "Not loaded" in note


def test_pdf_pages(ctx, tmp_path):
    f = tmp_path / "doc.pdf"
    Image.new("RGB", (400, 600), "red").save(f, save_all=True, append_images=[Image.new("RGB", (400, 600), "blue")])
    img, colors, note = look(preview.preview_file(ctx, str(f)))
    assert "page 1 of 2" in note and max(colors, key=lambda c: c[0])[0] > 240
    _, colors, note = look(preview.preview_file(ctx, str(f), page=2))
    assert "page 2 of 2" in note and max(c[2] for c in colors) > 240
    with pytest.raises(ToolError, match="2 page"):
        preview.preview_file(ctx, str(f), page=5)
    (tmp_path / "bad.pdf").write_text("not a pdf", encoding="utf-8")
    with pytest.raises(ToolError, match="cannot be drawn"):
        preview.preview_file(ctx, str(tmp_path / "bad.pdf"))


def test_image_and_blank_warning(ctx, tmp_path):
    Image.new("RGB", (40, 30), "white").save(tmp_path / "blank.png")
    assert "one single colour" in look(preview.preview_file(ctx, str(tmp_path / "blank.png")))[2]
    (tmp_path / "x.zip").write_bytes(b"1")
    with pytest.raises(ToolError, match="No preview"):
        preview.preview_file(ctx, str(tmp_path / "x.zip"))


def test_preview_follows_the_read_rules(settings, policy, tmp_path):
    from kiro import paths
    e = PermissionEngine(settings, policy)
    assert e.check("preview_file", {"path": str(paths.WORKSPACE / "a.svg")}).level == AUTO
    assert e.check("preview_file", {"path": str(tmp_path / "a.svg")}).level == ASK
    assert e.check("preview_file", {"path": str(paths.DATA_DIR / "a.svg")}).level == BLOCK
    assert e.check("browser_open", {"url": (tmp_path / "a.svg").as_uri()}).level == BLOCK
