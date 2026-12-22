"""Late interaction: every token of the question against every token of the passage.

Offline only (``late_interaction`` in config/browser.json): it narrows the candidates before the
cross-encoder in the full configuration, which the web app's is compared with. It is optional.
The model is pinned in models.lock.json, but the package that runs it, PyLate, brings in PyTorch,
so it stays in the ``spike`` dependency group, at the version in uv.lock:

    uv run --group spike inforce ...

A passage scores the sum, over the question's token vectors, of the best dot product with one of
the passage's token vectors.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import struct
from pathlib import Path

import numpy as np

from inforce import models_lock
from inforce.index.topk import top_k

MISSING = (
    "late interaction needs the optional PyLate package, which is not installed: "
    "use `uv run --group spike ...`, or turn late_interaction off"
)


class ColbertScorer:
    def __init__(
        self, role: str = "colbert", *, lock: dict | None = None, dest: str | Path = ".models"
    ) -> None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")  # only the pinned files, never a download
        try:
            from pylate import models as pylate_models
        except ImportError as exc:
            raise ImportError(MISSING) from exc

        lock = lock if lock is not None else models_lock.load_lock()
        for file in lock[role]["files"]:
            models_lock.read_pinned(role, file, dest=dest, lock=lock)
        folder = models_lock.path(role, "config.json", dest=dest, lock=lock).parent
        self.role = role
        self._pins = lock[role]["files"]
        self._version = importlib.metadata.version("pylate")
        self._model = pylate_models.ColBERT(model_name_or_path=str(folder), device="cpu")
        self._vectors = np.empty((0, 0), dtype=np.float32)  # every passage's tokens, in a row
        self._offsets = np.zeros(1, dtype=np.int64)  # passage i is [offsets[i], offsets[i + 1])

    def build(self, texts: list[str], cache_dir: str | Path | None = None) -> None:
        """Encode the passages (minutes for the corpus), or read them from ``cache_dir``."""
        made_from = (sorted(self._pins.items()), self._version, texts)
        key = hashlib.sha256(repr(made_from).encode("utf-8")).hexdigest()
        folder = Path(cache_dir) if cache_dir is not None else None
        if folder is not None and self._read(folder, key, len(texts)):
            return
        docs = self._encode(texts, is_query=False)
        self._offsets = np.concatenate([[0], np.cumsum([len(d) for d in docs])]).astype(np.int64)
        self._vectors = np.concatenate(docs)
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            for name, a in (("colbert", self._vectors), ("colbert_offsets", self._offsets)):
                tmp = folder / f".{name}.tmp.npy"
                np.save(tmp, a)
                tmp.replace(folder / f"{name}.npy")
            (folder / "colbert.sha256").write_text(key, encoding="ascii")  # last: all is there

    def _read(self, folder: Path, key: str, n: int) -> bool:
        try:
            if (folder / "colbert.sha256").read_text(encoding="ascii") != key:
                return False
            vectors = np.load(folder / "colbert.npy", mmap_mode="r", allow_pickle=False)
            offsets = np.load(folder / "colbert_offsets.npy", allow_pickle=False)
        except (OSError, ValueError, EOFError):
            return False
        if len(offsets) != n + 1 or offsets[-1] != len(vectors):
            return False
        self._vectors, self._offsets = vectors, offsets
        return True

    def _encode(self, texts: list[str], *, is_query: bool) -> list[np.ndarray]:
        out = self._model.encode(texts, is_query=is_query, batch_size=32, show_progress_bar=False)
        return [np.asarray(v, dtype=np.float32) for v in out]

    def rescore(self, query: str, cand: list[int], k: int) -> list[tuple[int, float]]:
        """The best ``k`` of the passages ``cand`` as ``(index, score)``, ties to the lower
        index."""
        if not cand:
            return []
        (q,) = self._encode([query], is_query=True)
        scores = np.zeros(len(self._offsets) - 1, dtype=np.float32)
        for i in cand:
            passage = self._vectors[self._offsets[i] : self._offsets[i + 1]]
            scores[i] = (q @ passage.T).max(axis=1).sum()
        return top_k(scores, k, among=np.array(cand))

    def write_1bit(self, path: str | Path) -> None:
        """The passages' vectors at one bit a dimension, for a browser that runs late interaction
        (``late_interaction`` "browser-1bit"; the current choice is "offline"). Little-endian:
        "CB1" and a zero byte, u32 passages n, u32 dimensions d, u32 offsets[n + 1], then for each
        token d / 8 bytes, lowest bit first, a bit being 1 where the value is above 0."""
        n, dim = len(self._offsets) - 1, self._vectors.shape[1]
        bits = np.packbits(np.asarray(self._vectors) > 0, axis=1, bitorder="little")
        Path(path).write_bytes(b"".join((
            b"CB1\0", struct.pack("<II", n, dim),
            self._offsets.astype("<u4").tobytes(), bits.tobytes(),
        )))
