"""The cross-encoder that reads a question and a passage together.

``Reranker`` runs the pinned ONNX file (``onnx`` of the role in models.lock.json, checked against
its sha256) in onnxruntime. A pair takes at most 512 tokens, and only the passage is cut.

One pair goes in at a time. The file is dynamically quantised, so in a batch a pair's score
would depend on the other passages (by up to 0.45 over eight questions on the corpus, 30
passages each). Alone it depends on the pair only, and takes no longer: 0.61 s against 0.67 s
for 30.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from inforce import models_lock

MAX_TOKENS = 512  # with special tokens; the model's position limit


class Reranker:
    def __init__(
        self, role: str = "reranker", *, lock: dict | None = None, dest: str | Path = ".models"
    ) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        lock = lock if lock is not None else models_lock.load_lock()
        entry = lock[role]

        def pinned(file: str) -> bytes:
            return models_lock.read_pinned(role, file, dest=dest, lock=lock)

        self.role = role
        self._tok = Tokenizer.from_str(pinned("tokenizer.json").decode("utf-8"))
        self._tok.no_truncation()
        self._tok.no_padding()
        self._session = ort.InferenceSession(
            pinned(entry["onnx"]), providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}

    def encode(self, query: str, text: str):
        """The pair as the model gets it: [CLS] question [SEP] passage [SEP]."""
        self._tok.enable_truncation(MAX_TOKENS, strategy="only_second")
        return self._tok.encode(query, text)

    def score(self, query: str, texts: list[str]) -> np.ndarray:
        """float32, one per text; higher is better. Raises ValueError if the question alone
        fills the limit."""
        self._tok.no_truncation()
        if len(self._tok.encode(query, "").ids) >= MAX_TOKENS:
            raise ValueError(f"the question is too long: it fills the {MAX_TOKENS} tokens a "
                             "question and passage may take together")
        return np.array([self._score(query, t) for t in texts], dtype=np.float32)

    def _score(self, query: str, text: str) -> np.float32:
        enc = self.encode(query, text)
        feed = {
            "input_ids": enc.ids,
            "attention_mask": enc.attention_mask,
            "token_type_ids": enc.type_ids,
        }
        out = self._session.run(
            None, {k: np.array([v], dtype=np.int64) for k, v in feed.items() if k in self._inputs}
        )
        return np.float32(out[0][0, 0])
