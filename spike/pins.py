"""Resolve the model pins (design §6) and write models.lock.json.

Retrieval roles: for each role this script asks the Hugging Face API for the repo's current
revision, checks that the files Transformers.js 4.3 needs are present (config.json with a supported
model_type, tokenizer.json, the ONNX file for the pinned dtype), resolves the licence, downloads
every pinned file into .models/<repo>/<revision>/ and records its sha256. LFS files are
cross-checked against the sha256 the API reports. Any licence other than MIT or Apache-2.0 stops
the run.

On-device answer models (llm_main, llm_small; pre-flight M3, M6): WebLLM loads these itself from
the Hub and from the prebuilt model-library repo. This script pins the Hub revision and the
library commit, records the download size WebLLM will fetch (for the consent dialog) and the
licence. They are opt-in downloads behind a consent click, so their licence set is wider:
Llama 3.2's community licence is allowed (M3), and its attribution notice is recorded verbatim for
the model-picker label. Nothing is downloaded for them here.

Requests are anonymous: no Hugging Face or GitHub token is read or sent.

Usage: uv run python spike/pins.py [--write models.lock.json] [--roles llm_main,llm_small]
"""

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inforce import models_lock

ALLOWED_LICENSES = {"mit", "apache-2.0"}
# Model types Transformers.js 4.3 maps to an encoder model class (checked in its MODEL_MAPPING).
TRANSFORMERS_JS_TYPES = {"bert", "modernbert"}
TOKENIZER = ["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]

# Per-backend file (G1 ruling 1, as amended by fix round 1 (a)): only the reranker also pins an fp16
# ONNX file of the same revision under "webgpu". The app loads it on WebGPU when the adapter reports
# shader-f16 and the pinned q8 file otherwise (WASM, or WebGPU without shader-f16). The pinned q8
# reranker is dynamically quantized (MatMulInteger) and takes 2.4 s for 30 pairs on WebGPU against
# 0.3 s in fp16. `inforce models fetch` gets this file by default. The embedders use their pinned q8
# file on both backends (the offline dense index is built from the same file; the 100 MB cap counts
# every automatic download), and keep their fp16 file as a variant. ColBERT has no per-backend file.
#
# Variants: other ONNX files of the same pinned revision that the spike can also measure
# (SPIKE_VARIANTS), recorded under "variants" with their sha256; `inforce models fetch` skips them
# unless --variants is given.
WEBGPU_ROLES = {"reranker"}
WEBGPU_REQUIRES = ["shader-f16"]
ROLES: dict[str, dict] = {
    "embedder": {
        "repo": "Xenova/bge-small-en-v1.5",
        "dtype": "q8",
        "onnx": "onnx/model_quantized.onnx",
        "files": ["config.json", *TOKENIZER],
        "pooling": "cls",
        "variants": {"fp16": "onnx/model_fp16.onnx"},
    },
    "embedder_alt": {
        "repo": "Snowflake/snowflake-arctic-embed-xs",
        "dtype": "q8",
        "onnx": "onnx/model_quantized.onnx",
        "files": ["config.json", *TOKENIZER, "1_Pooling/config.json"],
        "pooling": "cls",
        "variants": {"fp16": "onnx/model_fp16.onnx"},
    },
    "reranker": {
        "repo": "Xenova/ms-marco-MiniLM-L-6-v2",
        "dtype": "q8",
        "onnx": "onnx/model_quantized.onnx",
        "files": ["config.json", *TOKENIZER],
        "webgpu": {"dtype": "fp16", "onnx": "onnx/model_fp16.onnx"},
    },
    "colbert": {
        "repo": "mixedbread-ai/mxbai-edge-colbert-v0-17m",
        "dtype": "int8",
        # Hosted ONNX export at the repo root (Transformers.js: subfolder "", model_file_name
        # "model", dtype "int8" -> model_int8.onnx). PyLate weights for the offline reference.
        "onnx": "model_int8.onnx",
        "files": [
            "config.json",
            *TOKENIZER,
            "onnx_config.json",
            "modules.json",
            "sentence_bert_config.json",
            "config_sentence_transformers.json",
            "model.safetensors",
            "1_Dense/config.json",
            "1_Dense/model.safetensors",
            "2_Dense/config.json",
            "2_Dense/model.safetensors",
        ],
        "pylate": True,
        "variants": {"fp32": "model.onnx"},  # no fp16 export in the repo
    },
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": models_lock.USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def api_model(repo: str) -> dict:
    return json.loads(_get(f"{models_lock.HF_HOST}/api/models/{repo}?blobs=true"))


def card_text(repo: str, revision: str) -> str:
    return _get(models_lock.file_url(repo, revision, "README.md")).decode("utf-8", "replace")


def license_from_card_section(card: str) -> str | None:
    """The licence named in a model card's `## License` section, if it is MIT or Apache-2."""
    m = re.search(
        r"^##+\s*License\s*$(.*?)(?=^##\s|\Z)", card, re.MULTILINE | re.DOTALL | re.IGNORECASE
    )
    if not m:
        return None
    body = m.group(1)
    if re.search(r"\bApache[- ]?2(\.0)?\b", body, re.IGNORECASE):
        return "apache-2.0"
    if re.search(r"\bMIT\b", body):
        return "mit"
    return None


def resolve_license(info: dict, card: str) -> tuple[str, str]:
    """(licence, where it was read). Repo card metadata, then base model, then card section."""
    card_data = info.get("cardData") or {}
    lic = card_data.get("license")
    if isinstance(lic, str):
        return lic.lower(), f"{info['id']}@{info['sha']} card metadata"
    base = card_data.get("base_model")
    if isinstance(base, str):
        binfo = api_model(base)
        blic = (binfo.get("cardData") or {}).get("license")
        if isinstance(blic, str):
            return blic.lower(), f"base_model {binfo['id']}@{binfo['sha']} card metadata"
    sec = license_from_card_section(card)
    if sec:
        return sec, f"{info['id']}@{info['sha']} model card License section"
    return "unknown", f"{info['id']}@{info['sha']}"


def check_license(lic: str, role: str) -> None:
    if lic not in ALLOWED_LICENSES:
        raise SystemExit(f"{role}: licence {lic!r} is not MIT or Apache-2.0; refusing to pin")


def bge_query_prefix(info: dict) -> str:
    """bge's retrieval instruction, read from the BAAI model card's model table."""
    base = (info.get("cardData") or {}).get("base_model", info["id"])
    binfo = api_model(base)
    card = card_text(binfo["id"], binfo["sha"])
    name = binfo["id"].split("/")[-1]
    for line in card.splitlines():
        if f"[{binfo['id']}]" in line or f"[{name}]" in line:
            m = re.search(r"`([^`]+)`\s*\|\s*$", line)
            if m:
                return m.group(1)
    raise SystemExit(f"no query instruction found for {binfo['id']} in its model card")


def arctic_query_prefix(card: str) -> str:
    m = re.search(r"query_prefix\s*=\s*'([^']+)'", card)
    if not m:
        raise SystemExit("no query_prefix in the snowflake-arctic-embed-xs model card")
    return m.group(1)


def resolve_role(role: str, spec: dict, dest: str) -> dict:
    info = api_model(spec["repo"])
    if info["id"] != spec["repo"]:
        raise SystemExit(f"{role}: {spec['repo']} resolves to {info['id']}; update the candidate")
    rev = info["sha"]
    siblings = {s["rfilename"]: s for s in info.get("siblings", [])}
    wanted = [*spec["files"], spec["onnx"]]
    variants = spec.get("variants", {})
    webgpu = spec.get("webgpu")
    extra = [*variants.values(), *([webgpu["onnx"]] if webgpu else [])]
    missing = [f for f in [*wanted, *extra] if f not in siblings]
    if missing:
        raise SystemExit(f"{role}: {spec['repo']}@{rev} lacks {missing}")
    card = card_text(spec["repo"], rev)
    lic, lic_src = resolve_license(info, card)
    check_license(lic, role)

    def pin(f: str) -> str:
        target = models_lock.path(
            role, f, dest=dest, lock={role: {"repo": spec["repo"], "revision": rev}}
        )
        lfs = (siblings[f].get("lfs") or {}).get("sha256")
        if target.exists() and lfs and models_lock.sha256_file(target) == lfs:
            return lfs
        return models_lock.download(models_lock.file_url(spec["repo"], rev, f), target, lfs)

    files = {f: pin(f) for f in wanted}

    config = json.loads(
        models_lock.path(
            role, "config.json", dest=dest, lock={role: {"repo": spec["repo"], "revision": rev}}
        ).read_text()
    )
    if config.get("model_type") not in TRANSFORMERS_JS_TYPES:
        raise SystemExit(f"{role}: model_type {config.get('model_type')!r} not loadable")

    entry: dict = {
        "repo": spec["repo"],
        "revision": rev,
        "files": dict(sorted(files.items())),
        "dtype": spec["dtype"],
        "license": lic,
        "license_source": lic_src,
        "onnx": spec["onnx"],
    }
    if webgpu:
        if role not in WEBGPU_ROLES:
            raise SystemExit(f"{role}: only {sorted(WEBGPU_ROLES)} may pin a per-backend file")
        entry["webgpu"] = {
            "dtype": webgpu["dtype"],
            "onnx": webgpu["onnx"],
            "sha256": pin(webgpu["onnx"]),
            "requires": WEBGPU_REQUIRES,
        }
    if variants:
        entry["variants"] = {d: {"onnx": f, "sha256": pin(f)} for d, f in variants.items()}
    base = (info.get("cardData") or {}).get("base_model")
    if isinstance(base, str):
        entry["base_model"] = base
    if spec.get("pooling"):
        entry["pooling"] = spec["pooling"]
    if role == "embedder":
        entry["query_prefix"] = bge_query_prefix(info)
    elif role == "embedder_alt":
        entry["query_prefix"] = arctic_query_prefix(card)
    elif spec.get("pylate"):
        st = json.loads(
            models_lock.path(
                role,
                "config_sentence_transformers.json",
                dest=dest,
                lock={role: {"repo": spec["repo"], "revision": rev}},
            ).read_text()
        )
        entry["query_prefix"] = st["query_prefix"]
        entry["document_prefix"] = st["document_prefix"]
        entry["query_length"] = st["query_length"]
        entry["document_length"] = st["document_length"]
        entry["source"] = "hf"
    return entry


# --- on-device answer models (WebLLM) -----------------------------------------------------------

WEBLLM_VERSION = "0.2.89"
# WebLLM 0.2.89's prebuiltAppConfig: modelVersion "v0_2_87/base" under this library repo.
WEBLLM_LIB_REPO = "https://github.com/mlc-ai/binary-mlc-llm-libs.git"
WEBLLM_LIB_RAW = "https://raw.githubusercontent.com/mlc-ai/binary-mlc-llm-libs"
WEBLLM_LIB_DIR = "web-llm-models/v0_2_87/base"
# Opt-in downloads behind a consent click (M3): Llama 3.2's community licence is allowed here.
LLM_ALLOWED_LICENSES = {"mit", "apache-2.0", "llama3.2"}
# Attribution the Llama 3.2 Community License asks for (sections 1.b.i and 1.b.iii), copied
# verbatim from the licence text at LLAMA32_LICENSE_URL (sha256 LLAMA32_LICENSE_SHA256).
LLAMA32_LICENSE_URL = (
    "https://raw.githubusercontent.com/meta-llama/llama-models/"
    "0e0b8c519242d5833d8c11bffc1232b77ad7f301/models/llama3_2/LICENSE"
)
LLAMA32_LICENSE_SHA256 = "8cc15535a8a34b41888f644b339a1a9eb428af793a4f5e24df58a3e5b1487d74"
LLAMA32_NOTICE = (
    "Llama 3.2 is licensed under the Llama 3.2 Community License, "
    "Copyright \u00a9 Meta Platforms, Inc. All Rights Reserved."
)
LLAMA32_DISPLAY = "Built with Llama"

# The two ids of the research WebLLM config (and of WebLLM 0.2.89's prebuiltAppConfig).
# Overrides and VRAM figures are copied from that config's records.
LLM_ROLES: dict[str, dict] = {
    "llm_main": {
        "model_id": "Qwen3-1.7B-q4f16_1-MLC",
        "repo": "mlc-ai/Qwen3-1.7B-q4f16_1-MLC",
        "model_lib_file": "Qwen3-1.7B-q4f16_1_cs1k-webgpu.wasm",
        "vram_required_MB": 2036.66,
        "low_resource_required": True,
        "overrides": {"context_window_size": 4096},
        "chat": {"enable_thinking": False},  # Qwen3 runs with thinking off
    },
    "llm_small": {
        "model_id": "Llama-3.2-1B-Instruct-q4f16_1-MLC",
        "repo": "mlc-ai/Llama-3.2-1B-Instruct-q4f16_1-MLC",
        "model_lib_file": "Llama-3.2-1B-Instruct-q4f16_1_cs1k-webgpu.wasm",
        "vram_required_MB": 879.04,
        "low_resource_required": True,
        "overrides": {"context_window_size": 4096},
        "chat": {},
    },
}


def check_llm_license(lic: str, role: str) -> None:
    if lic not in LLM_ALLOWED_LICENSES:
        raise SystemExit(f"{role}: licence {lic!r} is not allowed for an on-device answer model")


def webllm_fetches(siblings: dict[str, dict], chat_config: dict) -> list[str]:
    """Files WebLLM 0.2.89 fetches from a model repo: chat config, tensor cache, weights, and
    tokenizer.json when the chat config lists it (else every listed tokenizer file)."""
    shards = sorted(f for f in siblings if re.fullmatch(r"params_shard_\d+\.bin", f))
    toks = chat_config.get("tokenizer_files", [])
    toks = ["tokenizer.json"] if "tokenizer.json" in toks else toks
    files = ["mlc-chat-config.json", "tensor-cache.json", *shards, *toks]
    missing = [f for f in files if f not in siblings]
    if missing:
        raise SystemExit(f"model repo lacks {missing}")
    return files


def _head_length(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": models_lock.USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def lib_commit() -> str:
    out = subprocess.run(
        ["git", "ls-remote", WEBLLM_LIB_REPO, "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return out.split()[0]


def resolve_llm(role: str, spec: dict, commit: str) -> dict:
    info = api_model(spec["repo"])
    if info["id"] != spec["repo"]:
        raise SystemExit(f"{role}: {spec['repo']} resolves to {info['id']}; update the candidate")
    rev = info["sha"]
    siblings = {s["rfilename"]: s for s in info.get("siblings", [])}
    chat_config = json.loads(_get(models_lock.file_url(spec["repo"], rev, "mlc-chat-config.json")))
    files = webllm_fetches(siblings, chat_config)
    lic, lic_src = resolve_license(info, "")
    check_llm_license(lic, role)
    model_lib = f"{WEBLLM_LIB_RAW}/{commit}/{WEBLLM_LIB_DIR}/{spec['model_lib_file']}"
    lib_bytes = _head_length(model_lib)
    weights = sum(int(siblings[f]["size"]) for f in files)
    entry: dict = {
        "source": "webllm",
        "webllm": WEBLLM_VERSION,
        "model_id": spec["model_id"],
        "repo": spec["repo"],
        "revision": rev,
        # A /resolve/<revision>/ URL: WebLLM appends resolve/main/ only when no revision is given.
        "model_url": f"{models_lock.HF_HOST}/{spec['repo']}/resolve/{rev}/",
        "model_lib": model_lib,
        "webllm_files": files,
        "model_bytes": weights,
        "model_lib_bytes": lib_bytes,
        "size_bytes": weights + lib_bytes,
        "size_mb": round((weights + lib_bytes) / 1e6, 1),
        "license": lic,
        "license_source": lic_src,
        "overrides": spec["overrides"],
        "vram_required_MB": spec["vram_required_MB"],
        "low_resource_required": spec["low_resource_required"],
        "chat": spec["chat"],
    }
    base = (info.get("cardData") or {}).get("base_model")
    if isinstance(base, str):
        entry["base_model"] = base
    if lic == "llama3.2":
        entry["license_text"] = LLAMA32_LICENSE_URL
        entry["license_text_sha256"] = LLAMA32_LICENSE_SHA256
        entry["attribution"] = LLAMA32_NOTICE
        entry["attribution_display"] = LLAMA32_DISPLAY
    return entry


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", default=str(models_lock.LOCK_PATH))
    ap.add_argument("--dest", default=".models")
    ap.add_argument("--roles", default=",".join([*ROLES, *LLM_ROLES]), help="comma list")
    args = ap.parse_args()
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    unknown = [r for r in roles if r not in ROLES and r not in LLM_ROLES]
    if unknown:
        raise SystemExit(f"unknown roles {unknown}")
    lock = {}
    out = Path(args.write)
    if out.exists():
        lock = json.loads(out.read_text(encoding="utf-8"))  # keep roles not resolved now
    commit = lib_commit() if any(r in LLM_ROLES for r in roles) else ""
    for role in roles:
        if role in ROLES:
            lock[role] = resolve_role(role, ROLES[role], args.dest)
        else:
            lock[role] = resolve_llm(role, LLM_ROLES[role], commit)
        print(f"{role}: {lock[role]['repo']}@{lock[role]['revision'][:8]} {lock[role]['license']}")
    out.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
