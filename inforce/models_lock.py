"""Pinned model files: read models.lock.json, fetch the files and check their sha256.

Layout on disk: `<dest>/<repo>/<revision>/<file>`. Downloads are anonymous (no token is sent).
A role marked `"source": "local"` holds files exported on this machine; `fetch` skips it.
A role marked `"source": "webllm"` (an on-device answer model) is loaded by WebLLM in the visitor's
browser from its own hosts after a consent click; `fetch` skips it too.
A role's `webgpu` file (fp16, for the reranker only, used on WebGPU when the adapter reports
shader-f16; the browser spike found it 8x faster there than the q8 file) is fetched by
default. Its `variants` (other ONNX dtypes measured by the browser spike) are fetched only on
request.
"""

import hashlib
import json
import os
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = ROOT / "models.lock.json"
HF_HOST = "https://huggingface.co"
USER_AGENT = "inforce-research/0.1 (non-commercial research project)"


class ModelHashError(Exception):
    """A downloaded file does not match the sha256 recorded in models.lock.json."""


def load_lock(lock_path: Path = LOCK_PATH) -> dict:
    return json.loads(Path(lock_path).read_text(encoding="utf-8"))


def _dest(dest: str | Path) -> Path:
    d = Path(dest)
    return d if d.is_absolute() else ROOT / d


def path(role: str, file: str, dest: str | Path = ".models", lock: dict | None = None) -> Path:
    """Local path of a pinned file: `<dest>/<repo>/<revision>/<file>`."""
    entry = (lock if lock is not None else load_lock())[role]
    return _dest(dest) / entry["repo"] / entry["revision"] / file


def file_url(repo: str, revision: str, file: str) -> str:
    return f"{HF_HOST}/{repo}/resolve/{revision}/{file}"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_pinned(
    role: str, file: str, dest: str | Path = ".models", lock: dict | None = None
) -> bytes:
    """The bytes of a pinned file, checked against its sha256 in models.lock.json.

    The hash is taken over the bytes returned, so what the caller loads is what was checked.
    Raises FileNotFoundError if the file is not fetched, ModelHashError if it differs.
    """
    lock = lock if lock is not None else load_lock()
    expected = lock[role]["files"][file]
    p = path(role, file, dest=dest, lock=lock)
    if not p.exists():
        raise FileNotFoundError(f"{p} not found: run `uv run inforce models fetch`")
    data = p.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected:
        raise ModelHashError(f"{p}: sha256 {sha} != pinned {expected}")
    return data


def download(url: str, target: Path, expected_sha: str | None = None, opener=None) -> str:
    """Download url to target atomically and return its sha256.

    If expected_sha is given and differs, nothing is written and ModelHashError is raised.
    """
    opener = opener or urllib.request.urlopen
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
    try:
        with os.fdopen(fd, "wb") as out, opener(req, timeout=120) as resp:
            for block in iter(lambda: resp.read(1 << 20), b""):
                h.update(block)
                out.write(block)
        sha = h.hexdigest()
        if expected_sha is not None and sha != expected_sha:
            raise ModelHashError(f"{url}: sha256 {sha} != pinned {expected_sha}")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
        return sha
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


SKIP_SOURCES = {"local", "webllm"}


def retrieval_roles(lock: dict) -> list[str]:
    """Roles whose files this repo pins and serves: not the language models, whose own runner fetches
    them."""
    return [r for r, e in lock.items() if e.get("source") not in SKIP_SOURCES]


def _pinned_files(entry: dict, variants: bool) -> dict[str, str]:
    files = dict(entry["files"])
    if "webgpu" in entry:
        files[entry["webgpu"]["onnx"]] = entry["webgpu"]["sha256"]
    if variants:
        files.update({v["onnx"]: v["sha256"] for v in entry.get("variants", {}).values()})
    return files


def fetch(
    dest: str | Path = ".models",
    lock: dict | None = None,
    opener=None,
    log: Callable[..., None] = print,
    variants: bool = False,
) -> list[Path]:
    """Download every pinned file that is missing or stale; return the local paths."""
    lock = lock if lock is not None else load_lock()
    out: list[Path] = []
    for role, entry in lock.items():
        if entry.get("source") in SKIP_SOURCES:
            log(f"skip {role}: source {entry['source']}")
            continue
        for file, sha in _pinned_files(entry, variants).items():
            target = path(role, file, dest=dest, lock=lock)
            if target.exists() and sha256_file(target) == sha:
                out.append(target)
                continue
            log(f"fetch {role}: {entry['repo']}@{entry['revision'][:8]} {file}")
            download(file_url(entry["repo"], entry["revision"], file), target, sha, opener)
            out.append(target)
    return out
