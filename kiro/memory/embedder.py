"""The small language model for the meaning search. It runs on this PC's processor, offline.

A model file is data, not a program. KIRO loads it only from its private folder (its own tools cannot write there) and only
when the file has exactly the fingerprint written below. If anything is missing or different, KIRO goes on with the word
search alone: a task never fails because of the search.
"""
import hashlib
import json
import threading
from pathlib import Path

from .. import paths

MAX_WORDPIECES = 256

# text -> numbers ("embedding"). Fingerprints: SHA-256 as published by the maker of the model.
MODELS = {
    "multilingual-e5-small": {
        "maker": "intfloat", "licence": "MIT", "file": "model_qint8_avx512_vnni.onnx",
        "from": "https://huggingface.co/intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3/",
        "there": {"model_qint8_avx512_vnni.onnx": "onnx/model_qint8_avx512_vnni.onnx"},
        "query": "query: ", "text": "passage: ",
        "sha256": {
            "model_qint8_avx512_vnni.onnx": "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
            "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"}},
}


class ModelMissing(RuntimeError):
    pass


def folder(name: str) -> Path:
    return paths.MODELS_DIR / name


def check_files(name: str, where: Path | None = None):
    """Raises ModelMissing when a file is not there or not the expected one."""
    d = where or folder(name)
    for file, want in MODELS[name]["sha256"].items():
        p = d / file
        if not p.is_file():
            raise ModelMissing(f"{name}: {file} is not installed")
        h = hashlib.sha256()
        with open(p, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        if h.hexdigest() != want:
            raise ModelMissing(f"{name}: {file} is not the expected file (other fingerprint)")


class SmallModel:
    """One model, loaded once. Safe to use from several threads."""

    def __init__(self, name: str, where: Path | None = None):
        self.name, self.spec = name, MODELS[name]
        d = where or folder(name)
        check_files(name, d)
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as e:
            raise ModelMissing(f"a program part for the meaning search is missing: {e.name}") from None
        self.np = np
        ort.disable_telemetry_events()                      # nothing about its use is reported anywhere
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.log_severity_level = 3
        self._run = ort.InferenceSession(str(d / self.spec["file"]), options, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._run.get_inputs()}
        self._tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        self._tok.enable_truncation(MAX_WORDPIECES)
        pad = json.loads((d / "tokenizer.json").read_text(encoding="utf-8")).get("padding") or {}
        self._tok.enable_padding(pad_id=pad.get("pad_id", self._tok.token_to_id("[PAD]") or 0),
                                 pad_token=pad.get("pad_token", "[PAD]"))
        self._lock = threading.Lock()

    def _forward(self, texts: list):
        np = self.np
        enc = self._tok.encode_batch(texts)
        feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64)}
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.array([e.type_ids for e in enc], dtype=np.int64)
        return self._run.run(None, feed)[0], feed["attention_mask"]

    def numbers(self, texts: list[str], query: bool = False):
        """One row of numbers for each text, length 1, so that the dot product is the similarity."""
        np, start = self.np, self.spec["query" if query else "text"]
        out = []
        with self._lock:
            for i in range(0, len(texts), 32):
                hidden, mask = self._forward([start + t for t in texts[i:i + 32]])
                m = mask[:, :, None].astype(np.float32)
                v = (hidden * m).sum(1) / m.sum(1)
                out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
        return np.concatenate(out).astype(np.float32)
