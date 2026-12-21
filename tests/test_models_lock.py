import hashlib
import io
import json
import re
from pathlib import Path

import pytest

from inforce import models_lock

ROOT = Path(__file__).resolve().parent.parent
ROLES = {"embedder", "embedder_alt", "reranker", "colbert"}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeOpener:
    """Serves fixed bytes per URL and records every request."""

    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = blobs
        self.requested: list[str] = []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.requested.append(url)
        return io.BytesIO(self.blobs[url])


def _lock(files: dict[str, str], **extra) -> dict:
    return {
        "embedder": {
            "repo": "org/model",
            "revision": "a" * 40,
            "files": files,
            "dtype": "q8",
            "license": "mit",
            **extra,
        }
    }


def test_path_layout(tmp_path):
    lock = _lock({"onnx/model_quantized.onnx": "0" * 64})
    p = models_lock.path("embedder", "onnx/model_quantized.onnx", dest=tmp_path, lock=lock)
    assert p == tmp_path / "org" / "model" / ("a" * 40) / "onnx" / "model_quantized.onnx"


def test_fetch_downloads_and_checks_sha(tmp_path):
    data = b"weights"
    lock = _lock({"config.json": _sha(data)})
    url = "https://huggingface.co/org/model/resolve/" + "a" * 40 + "/config.json"
    opener = FakeOpener({url: data})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None)
    assert opener.requested == [url]
    assert (
        models_lock.path("embedder", "config.json", dest=tmp_path, lock=lock).read_bytes() == data
    )


def test_fetch_rejects_wrong_sha_and_leaves_no_file(tmp_path):
    lock = _lock({"config.json": _sha(b"expected")})
    url = "https://huggingface.co/org/model/resolve/" + "a" * 40 + "/config.json"
    with pytest.raises(models_lock.ModelHashError):
        models_lock.fetch(
            dest=tmp_path, lock=lock, opener=FakeOpener({url: b"tampered"}), log=lambda *_: None
        )
    target = models_lock.path("embedder", "config.json", dest=tmp_path, lock=lock)
    assert not target.exists()
    assert list(target.parent.glob("*")) == []


def test_fetch_skips_files_already_present(tmp_path):
    data = b"weights"
    lock = _lock({"config.json": _sha(data)})
    target = models_lock.path("embedder", "config.json", dest=tmp_path, lock=lock)
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    opener = FakeOpener({})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None)
    assert opener.requested == []


def test_fetch_skips_local_exports(tmp_path):
    lock = _lock({"config.json": "0" * 64}, source="local")
    opener = FakeOpener({})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None)
    assert opener.requested == []


def test_fetch_skips_variants_unless_asked(tmp_path):
    data = b"fp16 weights"
    lock = _lock({}, variants={"fp16": {"onnx": "onnx/model_fp16.onnx", "sha256": _sha(data)}})
    url = "https://huggingface.co/org/model/resolve/" + "a" * 40 + "/onnx/model_fp16.onnx"
    opener = FakeOpener({url: data})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None)
    assert opener.requested == []
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None, variants=True)
    assert opener.requested == [url]


def test_committed_lock_shape():
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))
    assert ROLES <= set(lock)
    for role in ROLES:
        entry = lock[role]
        assert re.fullmatch(r"[\w.-]+/[\w.-]+", entry["repo"]), role
        assert re.fullmatch(r"[0-9a-f]{40}", entry["revision"]), role
        assert entry["files"], role
        for name, sha in entry["files"].items():
            assert re.fullmatch(r"[0-9a-f]{64}", sha), (role, name)
        assert entry["dtype"], role
        assert entry["license"] in {"mit", "apache-2.0"}, role
        for dtype, v in entry.get("variants", {}).items():
            assert re.fullmatch(r"[0-9a-f]{64}", v["sha256"]), (role, dtype)
    assert lock["embedder"]["query_prefix"].strip()
