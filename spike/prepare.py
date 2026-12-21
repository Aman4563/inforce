"""Inputs for the M1 browser spike, written to a gitignored folder (web/spike/data).

    uv run --group spike python spike/prepare.py --research <research dir> --out web/spike/data

Writes:
- chunks.json: the research chunker's chunks (a port of scripts/chunk_measure.py, same splitting);
- queries.json: 30 contents-table headings, one per Direction, sampled with seed 4563, verbatim;
- bm25.bin, bm25-vocab.json: BM25 postings for every chunk. Lucene BM25 as in bm25s "lucene"
  (k1 1.5, b 0.75), computed here; tokens are lower-cased runs of >= 2 word characters (the bm25s
  token pattern), with no stopwords and no stemming;
- dense_<role>.bin: int8 vectors and scales for every chunk, per embedder role;
- py_dense.json: Python onnxruntime vectors for 200 sampled chunks and the 30 queries (keys
  `<role>` for the pinned file and `<role>@<dtype>` for each WebGPU variant);
- py_rerank.json: cross-encoder scores for each query x its 30 BM25 candidates, and for the first
  20 scored as their own batch (as the browser's depth-20 run does);
- colbert_1bit.bin: PyLate document token vectors at 1 bit, every chunk;
- colbert_fp32_top10.json: fused top-50 candidates per query and the PyLate fp32 MaxSim top-10;
- py_colbert.json: PyLate query token ids and vectors, plus its prefix, pad and skiplist ids;

The q8/int8 ONNX files are dynamically quantized (activation scales span the whole batch), so the
Python references use the same batch shapes as the browser: one text per embedding call, and one
batch per reranking depth.
- sizes.json, stats.json: gzip sizes and reference numbers.

Model files come from models.lock.json via inforce.models_lock (run `inforce models fetch` first).
"""

import argparse
import functools
import gzip
import html
import json
import random
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from inforce import models_lock

MAX_TOKENS = 350
SEED = 4563
N_QUERIES = 30
N_PARITY_CHUNKS = 200
BM25_K1 = 1.5
BM25_B = 0.75
RRF_K = 60
TOP_K = 50
RERANK_DEPTH = 30
QUERY_MIN_WORDS = 4
QUERY_MAX_WORDS = 20


# --- chunker: a port of the research scripts/chunk_measure.py (same splitting) ---------------


def html_paragraphs(h: str) -> list[str]:
    """Paragraph texts of a Direction page, exactly as chunk_measure.py extracts them."""
    i = h.find("Previous Versions")
    j = h.find("Back to previous page")
    body = h[i:j] if i > 0 and j > i else h
    body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", body)
    body = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</li>|</h\d>|</div>|</td>", "\n", body)
    t = html.unescape(re.sub(r"(?s)<[^>]+>", " ", body))
    paras = [re.sub(r"[ \t\xa0]+", " ", p).strip() for p in t.split("\n")]
    return [p for p in paras if p]


def _ntok(tok, text: str) -> int:
    return len(tok.encode(text, add_special_tokens=False).ids)


def chunk_paragraphs(paras: list[str], tok, max_tokens: int = MAX_TOKENS) -> list[tuple[str, int]]:
    chunks: list[tuple[str, int]] = []
    cur: list[str] = []
    curtok = 0
    for p in paras:
        n = _ntok(tok, p)
        if cur and curtok + n > max_tokens:
            chunks.append(("\n".join(cur), curtok))
            cur, curtok = [], 0
        if n > max_tokens:  # split a long paragraph by words, as the research chunker does
            words = p.split()
            step = int(max_tokens / 1.4)
            for k in range(0, len(words), step):
                seg = " ".join(words[k : k + step])
                chunks.append((seg, _ntok(tok, seg)))
            continue
        cur.append(p)
        curtok += n
    if cur:
        chunks.append(("\n".join(cur), curtok))
    return chunks


def doc_id_for(path: Path) -> str:
    m = re.fullmatch(r"md(\d+)", path.stem)
    if not m:
        raise ValueError(f"unexpected research file name: {path.name}")
    return f"rbi:md:{m.group(1)}"


def chunk_directions(md_html: Path, tok, max_tokens: int = MAX_TOKENS) -> list[dict]:
    """Every chunk of every research Direction, in file order, with ids `<doc_id>#<n:04d>`."""
    out: list[dict] = []
    for f in sorted(Path(md_html).glob("*.html")):
        h = f.read_text(encoding="utf-8", errors="replace")
        doc = doc_id_for(f)
        for n, (text, ntok) in enumerate(chunk_paragraphs(html_paragraphs(h), tok, max_tokens)):
            out.append({"id": f"{doc}#{n:04d}", "doc_id": doc, "text": text, "tokens": ntok})
    return out


# --- queries: contents-table headings --------------------------------------------------------

_INNER_TABLE = re.compile(r"<table\b[^>]*>((?:(?!<table\b).)*?)</table>", re.DOTALL | re.IGNORECASE)
_ANCHOR = re.compile(r"<a\s[^>]*href=\"#[^\"]+\"[^>]*>(.*?)</a>", re.DOTALL | re.IGNORECASE)


def _clean(fragment: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def contents_headings(h: str) -> list[str]:
    """Entries of the page's contents tables: innermost tables listing >= 3 in-page anchors."""
    out: list[str] = []
    for m in _INNER_TABLE.finditer(h):
        entries = [_clean(a) for a in _ANCHOR.findall(m.group(1))]
        entries = [e for e in entries if e]
        if len(entries) >= 3:
            out += entries
    return out


def sample_queries(md_html: Path, n: int = N_QUERIES, seed: int = SEED) -> list[dict]:
    """n headings used verbatim, one from each of n Directions picked with a seeded RNG.

    Only headings of QUERY_MIN_WORDS..QUERY_MAX_WORDS words are eligible, so queries are sized like
    real questions rather than bare labels ("Annex I").
    """
    per_doc: dict[str, list[str]] = {}
    for f in sorted(Path(md_html).glob("*.html")):
        heads = contents_headings(f.read_text(encoding="utf-8", errors="replace"))
        ok = sorted({x for x in heads if QUERY_MIN_WORDS <= len(x.split()) <= QUERY_MAX_WORDS})
        if ok:
            per_doc[doc_id_for(f)] = ok
    rng = random.Random(seed)
    docs = rng.sample(sorted(per_doc), n)
    out, seen = [], set()
    for d in docs:
        choices = [x for x in per_doc[d] if x not in seen]
        text = rng.choice(choices)
        seen.add(text)
        out.append({"id": f"q{len(out):02d}", "text": text, "doc_id": d})
    return out


# --- BM25 (Lucene scoring as in bm25s "lucene"; the browser sums the stored scores) ---------


def bm25_tokenize(text: str) -> list[str]:
    """Lower-cased runs of >= 2 word characters (the bm25s token pattern); no stopwords."""
    return re.findall(r"\w{2,}", text.lower())


def build_bm25(texts: list[str], k1: float = BM25_K1, b: float = BM25_B) -> dict:
    import numpy as np

    docs = [bm25_tokenize(t) for t in texts]
    n = len(docs)
    lens = np.array([len(d) for d in docs], dtype=np.float64)
    avgdl = float(lens.mean())
    tf: dict[str, dict[int, int]] = {}
    for i, d in enumerate(docs):
        for w in d:
            tf.setdefault(w, {}).setdefault(i, 0)
            tf[w][i] += 1
    vocab = sorted(tf)
    idf = np.zeros(len(vocab), dtype=np.float32)
    offsets = [0]
    doc_ids: list[int] = []
    scores: list[float] = []
    for t, w in enumerate(vocab):
        post = tf[w]
        df = len(post)
        idf[t] = np.log(1 + (n - df + 0.5) / (df + 0.5))
        for i in sorted(post):
            f = post[i]
            s = idf[t] * f / (f + k1 * (1 - b + b * lens[i] / avgdl))
            doc_ids.append(i)
            scores.append(float(s))
        offsets.append(len(doc_ids))
    return {
        "vocab": vocab,
        "idf": idf,
        "offsets": np.array(offsets, dtype=np.uint32),
        "doc_ids": np.array(doc_ids, dtype=np.uint32),
        "scores": np.array(scores, dtype=np.float32),
        "n_docs": n,
    }


def write_bm25(index: dict, out: Path) -> None:
    """bm25.bin = u32 n_terms, u32 n_postings, u32 offsets[n_terms+1], u32 doc_ids[n], f32 scores[n]."""
    with open(out / "bm25.bin", "wb") as f:
        f.write(struct.pack("<II", len(index["vocab"]), len(index["doc_ids"])))
        f.write(index["offsets"].astype("<u4").tobytes())
        f.write(index["doc_ids"].astype("<u4").tobytes())
        f.write(index["scores"].astype("<f4").tobytes())
    vocab = {"vocab": index["vocab"], "idf": [round(float(x), 6) for x in index["idf"]]}
    (out / "bm25-vocab.json").write_text(json.dumps(vocab, ensure_ascii=False), encoding="utf-8")


def bm25_search(index: dict, query: str, k: int) -> list[int]:
    """Top-k chunk indices: float32 sums over deduped, sorted query terms; ties to lower index."""
    import numpy as np

    pos = {w: i for i, w in enumerate(index["vocab"])}
    acc = np.zeros(index["n_docs"], dtype=np.float32)
    for w in sorted(set(bm25_tokenize(query))):
        t = pos.get(w)
        if t is None:
            continue
        a, b = index["offsets"][t], index["offsets"][t + 1]
        acc[index["doc_ids"][a:b]] += index["scores"][a:b]
    return _topk(acc, k)


def _topk(scores, k: int) -> list[int]:
    import numpy as np

    order = np.lexsort((np.arange(len(scores)), -scores.astype(np.float64)))
    return [int(i) for i in order[:k]]


# --- dense int8 -----------------------------------------------------------------------------


def quantize_int8(vecs):
    import numpy as np

    scales = np.abs(vecs).max(axis=1) / 127.0
    scales[scales == 0] = 1.0
    codes = np.clip(np.rint(vecs / scales[:, None]), -127, 127).astype(np.int8)
    return codes, scales.astype(np.float32)


def write_dense(codes, scales, path: Path) -> None:
    """dense.bin = u32 n, u32 dim, i8 codes[n*dim], zero pad to 4 bytes, f32 scales[n]."""
    n, dim = codes.shape
    with open(path, "wb") as f:
        f.write(struct.pack("<II", n, dim))
        f.write(codes.tobytes())
        f.write(b"\0" * ((-n * dim) % 4))
        f.write(scales.astype("<f4").tobytes())


def dense_search(codes, scales, qvec, k: int) -> list[int]:
    import numpy as np

    s = (codes.astype(np.float32) @ qvec.astype(np.float32)) * scales
    return _topk(s, k)


def rrf(lists: list[list[int]], k: int = RRF_K, top: int = TOP_K) -> list[int]:
    acc: dict[int, float] = {}
    for lst in lists:
        for rank, d in enumerate(lst, start=1):
            acc[d] = acc.get(d, 0.0) + 1.0 / (k + rank)
    return [d for d, _ in sorted(acc.items(), key=lambda x: (-x[1], x[0]))[:top]]


# --- Python onnxruntime models --------------------------------------------------------------


@functools.cache
def _session_for(onnx_path: str):
    import onnxruntime as ort

    return ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])


def _session(role: str, lock: dict, dtype: str | None = None):
    """Session for the role's pinned ONNX file, or for one of its variants (other dtypes)."""
    e = lock[role]
    f = e["onnx"] if dtype in (None, e["dtype"]) else e["variants"][dtype]["onnx"]
    return _session_for(str(models_lock.path(role, f, lock=lock)))


def _tokenizer(role: str, lock: dict, max_length: int = 512):
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(models_lock.path(role, "tokenizer.json", lock=lock)))
    tok.enable_truncation(max_length)
    tok.enable_padding()
    return tok


def _feed(session, enc):
    import numpy as np

    names = {i.name for i in session.get_inputs()}
    feed = {
        "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
    }
    if "token_type_ids" in names:
        feed["token_type_ids"] = np.array([e.type_ids for e in enc], dtype=np.int64)
    return feed


def embed(role: str, texts: list[str], lock: dict, batch: int = 1, dtype: str | None = None):
    """CLS-pooled, L2-normalised vectors from the pinned ONNX file (same file as the browser).

    One text per call by default, as in the browser (dynamic quantization is batch-sensitive).
    """
    import numpy as np

    sess, tok = _session(role, lock, dtype), _tokenizer(role, lock)
    out = []
    for k in range(0, len(texts), batch):
        enc = tok.encode_batch(texts[k : k + batch])
        hidden = sess.run(None, _feed(sess, enc))[0]
        cls = hidden[:, 0, :]
        out.append(cls / np.linalg.norm(cls, axis=1, keepdims=True))
    return np.concatenate(out).astype(np.float32)


def rerank(query: str, texts: list[str], lock: dict, dtype: str | None = None):
    sess, tok = _session("reranker", lock, dtype), _tokenizer("reranker", lock)
    enc = tok.encode_batch([(query, t) for t in texts])
    return sess.run(None, _feed(sess, enc))[0][:, 0]


# --- ColBERT (PyLate reference) -------------------------------------------------------------


def colbert_reference(
    chunks: list[dict], queries: list[dict], cands: list[list[int]], lock: dict, out: Path
) -> dict:
    import os

    import numpy as np

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    from pylate import models as pl_models

    local = models_lock.path("colbert", "config.json", lock=lock).parent
    model = pl_models.ColBERT(model_name_or_path=str(local), device="cpu")
    docs = model.encode(
        [c["text"] for c in chunks], is_query=False, batch_size=32, show_progress_bar=False
    )
    docs = [np.asarray(d, dtype=np.float32) for d in docs]
    qtexts = [q["text"] for q in queries]
    qembs = [
        np.asarray(e, dtype=np.float32)
        for e in model.encode(qtexts, is_query=True, show_progress_bar=False)
    ]
    qtok = model.tokenize(qtexts, is_query=True)

    dim = docs[0].shape[1]
    lens = np.array([d.shape[0] for d in docs], dtype=np.uint32)
    offsets = np.concatenate([[0], np.cumsum(lens)]).astype(np.uint32)
    signs = np.concatenate(docs) > 0
    packed = np.packbits(signs, axis=1, bitorder="little")
    with open(out / "colbert_1bit.bin", "wb") as f:
        # u32 magic "CB1\0", u32 n_docs, u32 dim, u32 offsets[n+1], u8 bits[tokens * dim/8]
        f.write(b"CB1\0")
        f.write(struct.pack("<II", len(docs), dim))
        f.write(offsets.astype("<u4").tobytes())
        f.write(packed.tobytes())

    def maxsim(q, d):
        return float((q @ d.T).max(axis=1).sum())

    rows, py_overlap = [], []
    for qi, q in enumerate(qembs):
        c50 = cands[qi]
        fp = [maxsim(q, docs[i]) for i in c50]
        bit = [maxsim(q, np.where(docs[i] > 0, 1.0, -1.0).astype(np.float32)) for i in c50]
        top10 = [c50[j] for j in sorted(range(len(c50)), key=lambda j: (-fp[j], c50[j]))[:10]]
        top10_bit = [c50[j] for j in sorted(range(len(c50)), key=lambda j: (-bit[j], c50[j]))[:10]]
        c30 = c50[:30]
        top10_30 = [c30[j] for j in sorted(range(30), key=lambda j: (-fp[j], c30[j]))[:10]]
        py_overlap.append(len(set(top10) & set(top10_bit)) / 10)
        rows.append({"candidates": c50, "top10": top10, "top10_first30": top10_30})
    (out / "colbert_fp32_top10.json").write_text(json.dumps({"queries": rows}), encoding="utf-8")

    pyq = []
    for qi, e in enumerate(qembs):
        ids = [int(x) for x, m in zip(qtok["input_ids"][qi], qtok["attention_mask"][qi]) if m]
        if len(ids) != e.shape[0]:
            raise SystemExit(f"query {qi}: {len(ids)} token ids but {e.shape[0]} PyLate vectors")
        pyq.append({"input_ids": ids, "vectors": np.round(e, 6).tolist()})
    onnx_cfg = json.loads(models_lock.path("colbert", "onnx_config.json", lock=lock).read_text())
    for key, val in (
        ("query_prefix_id", model.query_prefix_id),
        ("document_prefix_id", model.document_prefix_id),
        ("query_length", model.query_length),
        ("document_length", model.document_length),
    ):
        if onnx_cfg[key] != val:
            raise SystemExit(f"colbert {key}: PyLate {val} != onnx_config.json {onnx_cfg[key]}")
    if model.do_query_expansion:
        raise SystemExit("colbert: query expansion is on; the browser encoder does not pad queries")
    pyc = {
        "query_prefix_id": int(model.query_prefix_id),
        "document_prefix_id": int(model.document_prefix_id),
        "pad_id": int(model.tokenizer.pad_token_id),
        "skiplist_ids": sorted(int(x) for x in model.skiplist),
        "query_length": int(model.query_length),
        "document_length": int(model.document_length),
        "do_lower_case": bool(onnx_cfg["do_lower_case"]),
        "queries": pyq,
    }
    (out / "py_colbert.json").write_text(json.dumps(pyc), encoding="utf-8")

    stats = {
        "colbert_doc_tokens": int(lens.sum()),
        "colbert_dim": int(dim),
        "colbert_py_1bit_vs_fp32_top10_overlap_mean": round(float(np.mean(py_overlap)), 4),
    }
    for dtype in [lock["colbert"]["dtype"], *lock["colbert"].get("variants", {})]:
        stats.update(_onnx_vs_pylate(qtok, qembs, lock, dtype))
    return stats


def _onnx_vs_pylate(qtok, qembs, lock: dict, dtype: str) -> dict:
    """Cosine of an ONNX file's query token vectors (onnxruntime) against PyLate."""
    import numpy as np

    sess = _session("colbert", lock, dtype)
    cos = []
    for qi, ref in enumerate(qembs):
        mask = np.asarray(qtok["attention_mask"][qi])
        ids = np.asarray(qtok["input_ids"][qi])[mask == 1][None, :].astype(np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        names = {i.name for i in sess.get_inputs()}
        feed = {k: v for k, v in feed.items() if k in names}
        out = sess.run(None, feed)[0][0]
        out = out / np.linalg.norm(out, axis=1, keepdims=True)
        cos += list((out * ref).sum(axis=1))
    return {
        f"colbert_onnx_{dtype}_vs_pylate_query_token_cosine_mean": round(float(np.mean(cos)), 5),
        f"colbert_onnx_{dtype}_vs_pylate_query_token_cosine_min": round(float(np.min(cos)), 5),
    }


# --- main -----------------------------------------------------------------------------------


def _gz(path: Path) -> int:
    return len(gzip.compress(path.read_bytes(), 9))


def main() -> None:
    import numpy as np
    from tokenizers import Tokenizer

    ap = argparse.ArgumentParser()
    ap.add_argument("--research", required=True, type=Path)
    ap.add_argument("--out", default=ROOT / "web" / "spike" / "data", type=Path)
    ap.add_argument("--skip-colbert", action="store_true")
    args = ap.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    lock = models_lock.load_lock()
    md_html = args.research / "rbi" / "md_html"

    bge = Tokenizer.from_file(str(models_lock.path("embedder", "tokenizer.json", lock=lock)))
    bge.no_truncation()
    bge.no_padding()
    chunks = chunk_directions(md_html, bge)
    queries = sample_queries(md_html)
    (out / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    (out / "queries.json").write_text(
        json.dumps(queries, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    texts = [c["text"] for c in chunks]
    print(f"chunks {len(chunks)}, queries {len(queries)}")

    index = build_bm25(texts)
    write_bm25(index, out)
    bm25_top = [bm25_search(index, q["text"], TOP_K) for q in queries]

    rng = random.Random(SEED)
    parity_idx = sorted(rng.sample(range(len(chunks)), N_PARITY_CHUNKS))
    py_dense: dict = {"chunk_index": parity_idx, "query_ids": [q["id"] for q in queries]}
    fused = None
    for role in ("embedder", "embedder_alt"):
        vecs = embed(role, texts, lock)
        codes, scales = quantize_int8(vecs)
        write_dense(codes, scales, out / f"dense_{role}.bin")
        prefix = lock[role].get("query_prefix", "")
        qv = embed(role, [prefix + q["text"] for q in queries], lock)
        py_dense[role] = {
            "chunks": np.round(vecs[parity_idx], 6).tolist(),
            "queries": np.round(qv, 6).tolist(),
        }
        for dtype in lock[role].get("variants", {}):  # WebGPU variants: parity set only
            py_dense[f"{role}@{dtype}"] = {
                "chunks": np.round(
                    embed(role, [texts[i] for i in parity_idx], lock, dtype=dtype), 6
                ).tolist(),
                "queries": np.round(
                    embed(role, [prefix + q["text"] for q in queries], lock, dtype=dtype), 6
                ).tolist(),
            }
        if role == "embedder":
            fused = [
                rrf([bm25_top[i], dense_search(codes, scales, qv[i], TOP_K)])
                for i in range(len(queries))
            ]
        print(f"embedded {role}")
    (out / "py_dense.json").write_text(json.dumps(py_dense), encoding="utf-8")

    rr = []
    for qi, q in enumerate(queries):
        cand = bm25_top[qi][:RERANK_DEPTH]
        s30 = rerank(q["text"], [texts[i] for i in cand], lock)
        s20 = rerank(q["text"], [texts[i] for i in cand[:20]], lock)
        row = {
            "candidates": cand,
            "scores": [round(float(x), 6) for x in s30],
            "scores20": [round(float(x), 6) for x in s20],
        }
        for dtype in lock["reranker"].get("variants", {}):
            v30 = rerank(q["text"], [texts[i] for i in cand], lock, dtype=dtype)
            v20 = rerank(q["text"], [texts[i] for i in cand[:20]], lock, dtype=dtype)
            row[f"scores@{dtype}"] = [round(float(x), 6) for x in v30]
            row[f"scores20@{dtype}"] = [round(float(x), 6) for x in v20]
        rr.append(row)
    (out / "py_rerank.json").write_text(json.dumps({"queries": rr}), encoding="utf-8")
    print("reranked")

    stats: dict = {
        "chunks": len(chunks),
        "queries": len(queries),
        "max_chunk_tokens": max(c["tokens"] for c in chunks),
        "mean_chunk_tokens": round(sum(c["tokens"] for c in chunks) / len(chunks), 1),
    }
    if not args.skip_colbert:
        stats.update(colbert_reference(chunks, queries, fused, lock, out))
        print("colbert reference done")
    (out / "stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")

    names = [
        "chunks.json",
        "bm25.bin",
        "bm25-vocab.json",
        "dense_embedder.bin",
        "dense_embedder_alt.bin",
        "colbert_1bit.bin",
    ]
    sizes = {
        n: {"bytes": (out / n).stat().st_size, "bytes_gzip": _gz(out / n)}
        for n in names
        if (out / n).exists()
    }
    (out / "sizes.json").write_text(json.dumps(sizes, indent=1), encoding="utf-8")
    print(json.dumps({"stats": stats, "sizes": sizes}, indent=1))


if __name__ == "__main__":
    main()
