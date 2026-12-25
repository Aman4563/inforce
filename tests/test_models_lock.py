import hashlib
import io
import json
import re
from pathlib import Path

import pytest

from inforce import models_lock

ROOT = Path(__file__).resolve().parent.parent
ROLES = {"embedder", "embedder_alt", "reranker", "colbert"}
LLM_ROLES = {"llm_main", "llm_small"}
DRAFT_ROLES = {"ollama": "draft_llm", "ollama_b": "draft_llm_b"}  # by its name in config/llm.json
# Only the reranker pins a per-backend (WebGPU) file, where fp16 is much faster; the embedders keep
# their fp16 file as a variant (measured, not shipped).
WEBGPU_ROLES = {"reranker"}
FP16_VARIANT_ROLES = {"embedder", "embedder_alt"}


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


def test_fetch_gets_the_webgpu_file_by_default(tmp_path):
    data = b"fp16 weights"
    lock = _lock(
        {},
        webgpu={"dtype": "fp16", "onnx": "onnx/model_fp16.onnx", "sha256": _sha(data)},
    )
    url = "https://huggingface.co/org/model/resolve/" + "a" * 40 + "/onnx/model_fp16.onnx"
    opener = FakeOpener({url: data})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None)
    assert opener.requested == [url]


def test_fetch_skips_webllm_roles(tmp_path):
    lock = {
        "llm_main": {
            "source": "webllm",
            "repo": "mlc-ai/x",
            "revision": "b" * 40,
            "webllm_files": ["params_shard_0.bin"],
        }
    }
    opener = FakeOpener({})
    models_lock.fetch(dest=tmp_path, lock=lock, opener=opener, log=lambda *_: None, variants=True)
    assert opener.requested == []


def test_retrieval_roles_skip_llms():
    lock = {"embedder": {"repo": "a/b"}, "llm_main": {"source": "webllm"},
            "draft_llm": {"source": "local"}}
    assert models_lock.retrieval_roles(lock) == ["embedder"]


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
        if role in WEBGPU_ROLES:
            w = entry["webgpu"]
            assert w["dtype"] == "fp16" and w["requires"] == ["shader-f16"], role
            assert w["onnx"].endswith("_fp16.onnx") and w["onnx"] != entry["onnx"], role
            assert re.fullmatch(r"[0-9a-f]{64}", w["sha256"]), role
            assert "fp16" not in entry.get("variants", {}), role
        else:
            assert "webgpu" not in entry, role
        if role in FP16_VARIANT_ROLES:
            assert entry["variants"]["fp16"]["onnx"] == "onnx/model_fp16.onnx", role
    assert lock["embedder"]["query_prefix"].strip()


def test_the_local_models_are_the_ones_the_config_runs():
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))
    config = json.loads((ROOT / "config" / "llm.json").read_text(encoding="utf-8"))
    from inforce.llm import LOCAL

    assert set(DRAFT_ROLES) == set(LOCAL)
    for backend, role in DRAFT_ROLES.items():
        e = lock[role]
        assert (e["model"], e["digest"]) == (config[backend]["model"], config[backend]["digest"])
        assert e["source"] == "local" and e["runner"] == "ollama" and "files" not in e
        assert re.fullmatch(r"[0-9a-f]{64}", e["digest"]) and e["size_bytes"] > 10**9
        assert e["license"] in {"mit", "apache-2.0"}


def test_committed_lock_llm_shape():
    lock = json.loads((ROOT / "models.lock.json").read_text(encoding="utf-8"))
    assert LLM_ROLES <= set(lock)
    assert set(lock) == ROLES | LLM_ROLES | set(DRAFT_ROLES.values())
    for role in LLM_ROLES:
        e = lock[role]
        assert e["source"] == "webllm" and e["webllm"] == "0.2.89", role
        assert re.fullmatch(r"[0-9a-f]{40}", e["revision"]), role
        assert e["model_url"] == f"https://huggingface.co/{e['repo']}/resolve/{e['revision']}/"
        assert re.fullmatch(
            r"https://raw\.githubusercontent\.com/mlc-ai/binary-mlc-llm-libs/[0-9a-f]{40}/"
            r"web-llm-models/v0_2_87/base/" + re.escape(e["model_id"].removesuffix("-MLC")) +
            r"_cs1k-webgpu\.wasm",
            e["model_lib"],
        ), role
        assert e["size_bytes"] == e["model_bytes"] + e["model_lib_bytes"] > 100_000_000, role
        assert e["size_mb"] == round(e["size_bytes"] / 1e6, 1), role
        assert "files" not in e and e["webllm_files"][0] == "mlc-chat-config.json", role
        assert e["license"] in {"mit", "apache-2.0", "llama3.2"}, role
        if e["license"] == "llama3.2":  # its licence requires attribution, on the picker label
            assert e["attribution"].startswith("Llama 3.2 is licensed under the Llama 3.2")
            assert e["attribution_display"] == "Built with Llama"
    assert lock["llm_main"]["model_id"] == "Qwen3-1.7B-q4f16_1-MLC"
    assert lock["llm_main"]["chat"] == {"enable_thinking": False}
    assert lock["llm_small"]["model_id"] == "Llama-3.2-1B-Instruct-q4f16_1-MLC"
