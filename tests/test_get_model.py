"""The setup step that gets the language model. A small stand-in website is used, nothing comes from the internet."""
import hashlib
import http.server
import threading

import pytest

from kiro import paths
from kiro.memory import embedder, get_model


@pytest.fixture()
def website(monkeypatch, tmp_path):
    asked, files = [], {"/onnx/m.onnx": b"model " * 500, "/tokenizer.json": b"{}"}

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            if len(asked) <= files.get("broken", 0):
                return self.connection.close()
            self.send_response(200)
            self.send_header("Content-Length", str(len(files[self.path])))
            self.end_headers()
            self.wfile.write(files[self.path])

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(paths, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setitem(embedder.MODELS, "m", {"from": f"http://127.0.0.1:{server.server_address[1]}/", "there": {"m.onnx": "onnx/m.onnx"},
                                               "sha256": {"m.onnx": hashlib.sha256(files["/onnx/m.onnx"]).hexdigest(), "tokenizer.json": hashlib.sha256(b"{}").hexdigest()}})
    yield files
    server.shutdown()


def test_files_are_fetched_once(website, tmp_path):
    said = []
    assert get_model.get("m", said.append) and get_model.get("m", said.append)
    assert said[-1] == "m is already there." and sorted(p.name for p in (tmp_path / "models" / "m").iterdir()) == ["m.onnx", "tokenizer.json"]


def test_a_broken_download(website, tmp_path):
    website["broken"], said = 2, []
    assert get_model.get("m", said.append)
    website["broken"] = 99
    (tmp_path / "models" / "m" / "m.onnx").unlink()
    assert not get_model.get("m", said.append) and "KIRO works without it" in said[-1]
    assert not list((tmp_path / "models" / "m").glob("*.part"))


def test_another_file_is_thrown_away(website, tmp_path):
    website["/onnx/m.onnx"] = b"something else"
    assert not get_model.get("m", lambda s: None) and list((tmp_path / "models" / "m").iterdir()) == []


def test_the_real_address_has_a_fixed_version():
    spec = embedder.MODELS[get_model.MODEL]
    assert spec["from"].startswith("https://huggingface.co/intfloat/multilingual-e5-small/resolve/") and "main" not in spec["from"]
    assert all(len(x) == 64 for x in spec["sha256"].values())
