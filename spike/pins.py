"""Resolve the retrieval model pins (design §6) and write models.lock.json.

For each role this script asks the Hugging Face API for the repo's current revision, checks that
the files Transformers.js 4.3 needs are present (config.json with a supported model_type,
tokenizer.json, the ONNX file for the pinned dtype), resolves the licence, downloads every pinned
file into .models/<repo>/<revision>/ and records its sha256. LFS files are cross-checked against the
sha256 the API reports. Any licence other than MIT or Apache-2.0 stops the run.

Requests are anonymous: no Hugging Face token is read or sent.

Usage: uv run python spike/pins.py [--write models.lock.json]
"""

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inforce import models_lock

ALLOWED_LICENSES = {"mit", "apache-2.0"}
# Model types Transformers.js 4.3 maps to an encoder model class (checked in its MODEL_MAPPING).
TRANSFORMERS_JS_TYPES = {"bert", "modernbert"}
TOKENIZER = ["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]

# Variants: other ONNX files of the same pinned revision that the spike can also measure (by
# default on plain WebGPU only; SPIKE_VARIANTS widens that). The pinned q8/int8 files are
# dynamically quantized (MatMulInteger), and their slow WebGPU timings are consistent with those
# ops running on the CPU. Variants are recorded under "variants" with their sha256;
# `inforce models fetch` skips them unless --variants is given.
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
        "variants": {"fp16": "onnx/model_fp16.onnx"},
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
    missing = [f for f in [*wanted, *variants.values()] if f not in siblings]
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", default=str(models_lock.LOCK_PATH))
    ap.add_argument("--dest", default=".models")
    args = ap.parse_args()
    lock = {}
    out = Path(args.write)
    if out.exists():
        lock = json.loads(out.read_text(encoding="utf-8"))  # keep roles added by later tasks
    for role, spec in ROLES.items():
        lock[role] = resolve_role(role, spec, args.dest)
        print(f"{role}: {lock[role]['repo']}@{lock[role]['revision'][:8]} {lock[role]['license']}")
    out.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
