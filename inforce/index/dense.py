"""Dense vectors for passages and queries, and the int8 index they are searched in.

``Embedder`` runs the ONNX file the web app loads (``onnx`` of the role in models.lock.json,
checked against its sha256) in onnxruntime: at most 512 tokens with [CLS] and [SEP], the
[CLS] vector, L2-normalised. A query gets the role's ``query_prefix``; a passage does not.

One text goes in at a time, as in the browser. The file is dynamically quantised, so its
activation scales span the whole batch, and a vector would otherwise depend on what else was
in the batch.

Passage vectors are cached as ``<cache_dir>/<revision>/<made with>/<sha256(text)>.npy``, where
``made with`` is 16 hex digits of a hash of the ONNX file, the tokenizer file and the onnxruntime
version: one revision holds several model files. A cache file that cannot be read, or has the
wrong shape, is made again. Queries are not cached.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
from pathlib import Path

import numpy as np

from inforce import models_lock
from inforce.index.topk import top_k

CACHE_DIR = Path("data/cache/emb")
MAX_TOKENS = 512  # with special tokens; the models' position limit


class Embedder:
    def __init__(
        self,
        role: str,
        *,
        lock: dict | None = None,
        dest: str | Path = ".models",
        cache_dir: str | Path = CACHE_DIR,
    ) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        lock = lock if lock is not None else models_lock.load_lock()
        entry = lock[role]
        if entry["pooling"] != "cls":
            raise ValueError(f"{role}: pooling {entry['pooling']!r} is not supported")

        def pinned(file: str) -> bytes:
            return models_lock.read_pinned(role, file, dest=dest, lock=lock)

        self.role = role
        self.query_prefix: str = entry["query_prefix"]
        self.dim = int(json.loads(pinned("config.json"))["hidden_size"])
        files = entry["files"]
        made_with = json.dumps([files[entry["onnx"]], files["tokenizer.json"], ort.__version__])
        self._cache = (Path(cache_dir) / entry["revision"]
                       / hashlib.sha256(made_with.encode("utf-8")).hexdigest()[:16])
        self._tok = Tokenizer.from_str(pinned("tokenizer.json").decode("utf-8"))
        self._tok.enable_truncation(MAX_TOKENS)
        self._tok.no_padding()
        self._session = ort.InferenceSession(
            pinned(entry["onnx"]), providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def count_tokens(self, text: str) -> int:
        """Tokens the model is given for ``text``, special tokens included: at most MAX_TOKENS."""
        return len(self._tok.encode(text).ids)

    def exceeds_limit(self, text: str) -> bool:
        """True if the end of ``text`` is cut off before the model sees it."""
        return bool(self._tok.encode(text).overflowing)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        """float32[n, dim], unit length."""
        out = np.empty((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            path = self._cache / f"{hashlib.sha256(text.encode('utf-8')).hexdigest()}.npy"
            v = self._cached(path)
            if v is None:
                v = self._embed(text)
                self._store(path, v)
            out[i] = v
        return out

    def embed_query(self, q: str) -> np.ndarray:
        """float32[dim], unit length, of the query with the role's prefix."""
        return self._embed(self.query_prefix + q)

    def _embed(self, text: str) -> np.ndarray:
        enc = self._tok.encode(text)
        feed = {
            "input_ids": enc.ids,
            "attention_mask": enc.attention_mask,
            "token_type_ids": enc.type_ids,
        }
        hidden = self._session.run(
            None, {k: np.array([v], dtype=np.int64) for k, v in feed.items() if k in self._inputs}
        )[0]
        cls = hidden[0, 0]
        return (cls / np.linalg.norm(cls)).astype(np.float32)

    def _cached(self, path: Path) -> np.ndarray | None:
        try:
            v = np.load(path, allow_pickle=False)
        except (OSError, ValueError, EOFError):
            return None
        ok = v.shape == (self.dim,) and v.dtype == np.float32 and np.isfinite(v).all()
        return v if ok else None

    @staticmethod
    def _store(path: Path, v: np.ndarray) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.stem}.{os.getpid()}.tmp")
        with tmp.open("wb") as f:
            np.save(f, v)
        os.replace(tmp, path)


# ------------------------------------------------------------------ int8


def quantize_int8(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """``(codes int8[n, d], scales float32[n])``: each vector is ``codes * scale``, with
    ``scale = max|v| / 127``. A zero vector gets scale 0."""
    scales = (np.abs(v).max(axis=1) / 127).astype(np.float32)
    safe = np.where(scales == 0, np.float32(1), scales)
    codes = np.clip(np.rint(v / safe[:, None]), -127, 127).astype(np.int8)
    return codes, scales


def dense_search(
    q: np.ndarray, codes: np.ndarray, scales: np.ndarray, k: int = 50
) -> list[tuple[int, float]]:
    """The best ``k`` passages as ``(index, score)``, ties to the lower index.

        total[i] = ((q[0] * codes[i, 0]) + q[1] * codes[i, 1]) + ... up to dimension d - 1
        score[i] = f32(total[i] * scale[i])

    in float64, with ``q`` and ``scale`` float32, one dimension after another in that order, and
    one rounding to float32 at the end. The order is binding: a matrix product adds in an order
    that depends on the processor and on where the row stands, so equal rows would not tie.
    """
    total = np.zeros(len(codes), dtype=np.float64)
    part = np.empty_like(total)
    for column, x in zip(codes.T, np.asarray(q, dtype=np.float32).astype(np.float64), strict=True):
        total += np.multiply(column, x, out=part)
    return top_k((total * scales.astype(np.float64)).astype(np.float32), k)


def dense_bytes(codes: np.ndarray, scales: np.ndarray) -> bytes:
    """``dense.bin``, little-endian: u32 n, u32 dim, i8 codes[n * dim], zeros to a multiple of
    4 bytes, f32 scales[n]."""
    n, dim = codes.shape
    return b"".join((
        struct.pack("<II", n, dim),
        codes.astype(np.int8).tobytes(),
        b"\0" * (-n * dim % 4),
        scales.astype("<f4").tobytes(),
    ))


def read_dense(data: bytes) -> tuple[np.ndarray, np.ndarray]:
    """``(codes, scales)`` from ``dense.bin``. Raises ValueError if its length is not the one its
    header gives."""
    n, dim = struct.unpack_from("<II", data) if len(data) >= 8 else (0, 0)
    pad = -n * dim % 4
    size = 8 + n * dim + pad + 4 * n
    if len(data) != size:
        raise ValueError(f"dense.bin has {len(data)} bytes, not {size}")
    codes = np.frombuffer(data, np.int8, n * dim, 8).reshape(n, dim)
    return codes, np.frombuffer(data, "<f4", n, 8 + n * dim + pad).astype(np.float32)
