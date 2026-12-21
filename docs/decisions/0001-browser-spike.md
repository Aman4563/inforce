# 0001: Browser spike (gate G1)

Status: decided on 2026-12-22 (Task 3). Not provisional: every deciding measurement ran below its session's load threshold. The thresholds and the one re-run session are explained under "Load on a shared machine".

**S4 chose W0: there are no on-device answers in release 1.** Per G1, Task 26 is skipped and the owner is told. Neither answer model gets its first token within 3 s. The first token arrives within 10 ms of WebLLM finishing prefill, and the 6-chunk prompts are 2,031–2,415 tokens long. On this machine that takes 4.5–5.7 s for the 1B model and 7.2–8.6 s for the 1.7B model. Both models fail this check, whatever the JSON results.

## Decision

| Gate | Chosen | Measured reason |
|---|---|---|
| Isolation | **on** (COOP `same-origin` + COEP `credentialless`) | The WASM cross-encoder takes 7,819 ms for 30 pairs (p50) without isolation and 2,169 ms with it, 72.3% faster (20% needed). Every retrieval model loaded from the network under isolation, and both answer models downloaded under it too. |
| S1 embedder | **E2** `embedder_alt` (snowflake-arctic-embed-xs) | E1 passes every quality and latency check on both backends. On WebGPU, though, its fp16 file (67.5 MB) plus the reranker's fp16 file (46.3 MB) comes to 113.8 MB, over the 100 MB cap. E2 comes to 92.3 MB on WebGPU and 47.5 MB on WASM. Its chunk cosine against Python is 1.0000 (fp16) and 0.9997 (q8). Query embedding takes 8.2 ms on WebGPU and 4.3 ms on WASM; retrieval plus fusion takes 1.5–1.8 ms. |
| S2 reranker | **R30**: depth 30, no progressive rendering | 30 pairs take 303 ms on WebGPU (fp16) and 2,169 ms on WASM with isolation. Top-8 overlap with Python has p50 1.0 on both. |
| S3 late interaction | **LI0, offline only** (`"offline"`) | LI1 fails the 1-bit vs fp32 top-10 overlap on both backends: p50 0.50, mean 0.457, against 0.8 needed. The same scheme in Python gives 0.45, so the browser is not the cause. LI1 also fails the cap on WebGPU (114.0 MB). LI2 fails on WebGPU: encoding 30 and MaxSim take 1,230 ms against 500 ms, because ColBERT has no per-backend file and runs int8. It also fails the cap there (113.2 MB). LI2 passes on WASM (1,059 ms), but R11 needs both backends. As pre-flight M5 requires, the app never uses the term. |
| S4 on-device answers | **W0** | W1 (`llm_main`): first token 8.28 s and total 19.52 s (p50), 9 of 10 schema-valid. W2 (`llm_small`): first token 5.19 s, total 13.33 s, 3 of 10 schema-valid; 7 of 10 answers stopped at the 400-token limit. |

`config/browser.json`, written by `uv run python -m inforce.browser_config --results docs/decisions/0001-browser-spike.json --write config/browser.json --record docs/decisions/0001-browser-spike.md`:

```json
{
  "embedder": {"role": "embedder_alt"},
  "reranker": {"depth": 30, "progressive": false},
  "late_interaction": "offline",
  "llm": {"offer": [], "default": null},
  "isolation": true,
  "allowed_hosts": {
    "evidence": ["huggingface.co", "us.aws.cdn.hf.co"],
    "llm": ["huggingface.co", "raw.githubusercontent.com", "us.aws.cdn.hf.co"]
  },
  "provisional": false,
  "provisional_reason": null
}
```

CI checks that this file is exactly `decide()` of the committed results and that the generated block below is exactly `render()` of them (`tests/test_decision_record.py`).

## Model files per backend (controller ruling 1)

- **Embedder and reranker.** On WebGPU, when the adapter reports `shader-f16`, these load the `webgpu` file pinned in `models.lock.json` (fp16). Otherwise they load the pinned q8 file on WASM. ColBERT has no per-backend file and uses its hosted int8 file everywhere.
  - The q8 files are dynamically quantised (`MatMulInteger`). On WebGPU they are 3–8× slower than fp16 (E2 query embedding: 26.9 vs 8.2 ms; 30 reranker pairs: 2,406 vs 303 ms), which is why the per-backend file exists.
- **Offline index.** It is built with the pinned q8 file, so on WebGPU an fp16 query is compared with q8 chunk vectors. The cross-dtype cosine below was computed in Python from `web/spike/data/py_dense.json`; it must be at least 0.99:

  | Role | Chunk cosine, fp16 vs q8 (n = 200) | Query cosine, fp16 vs q8 (n = 30) |
  |---|---|---|
  | embedder (E1) | mean 0.9974, min 0.9949 | mean 0.9960, min 0.9943 |
  | embedder_alt (E2) | mean 0.9983, min 0.9973 | mean 0.9975, min 0.9954 |

  The browser agrees: in the `query_cosine_python_pinned` rows, a browser fp16 query against the Python q8 query has p50 0.9961 for E1 and 0.9976 for E2.

## The 100 MB cap (controller ruling 2)

The per-visit automatic download for evidence mode is the embedder, reranker and late-interaction files for the backend in use. MB means 10^6 bytes, and exactly 100 MB passes. The answer models are outside the cap because they sit behind a consent click. `decide()` tries the options in table order:

| Option | WebGPU (fp16 where pinned) | WASM (q8 / int8) |
|---|---|---|
| E1 + reranker | 67,461,657 + 46,322,775 = **113.8 MB (over)** | 34,726,871 + 23,856,961 = 58.6 MB |
| E2 + reranker | 46,011,705 + 46,322,775 = **92.3 MB** | 23,686,811 + 23,856,961 = **47.5 MB** |
| E2 + reranker + LI1 (ColBERT int8 + 1-bit file 848,970 gzip) | 114.0 MB (over) | 69.2 MB |
| E2 + reranker + LI2 (ColBERT int8 20,834,421) | 113.2 MB (over) | 68.4 MB |

Not counted by ruling 2, but downloaded on every first visit as well: the self-hosted onnxruntime-web WASM (6,596,786 bytes gzip), the spike's data files (2,108,432 bytes gzip for the chunks, BM25 and the E2 index), and the page's JS. On WebGPU, 92.3 MB plus the ORT WASM comes to 98.9 MB, and adding the data files makes 101.0 MB. Whether the cap includes the runtime and data is not settled by ruling 2. If it does, the WebGPU path is already about 1 MB over, and Task 8's full corpus will grow the indexes.

## Load on a shared machine (controller ruling 5 and its amendment)

- **Calibration.** One idle run covered all four sessions with N = 5 and no per-block wait, holding the shared measure lock throughout. The load average before each session, after its wait, was below 4 every time: webgpu 3.52 (waited 1.5 min), wasm 3.51 (7 min), webgpu+iso 3.41 (0 min) and wasm+iso 3.94 (0.5 min). Raising the threshold was therefore allowed. Within the sessions, load1 rose to 9.04 on webgpu (mean 6.78, with ambient load from other projects at the same time), 4.18 on wasm (1 ORT thread), 5.42 on webgpu+iso and 4.98 on wasm+iso.
- **Thresholds chosen.** Every session waits for load1 below 4 before it starts (`SPIKE_START_MAX=4`, 30 min budget). Each block then waits up to 90 s for load1 below the session's `SPIKE_LOAD_MAX`, which sits just above that session's own calibrated peak: 5.5 for webgpu+iso, 5 for wasm+iso and 4.5 for plain wasm. With a flat threshold of 4, 64 of 67, 29 of 32 and 3 of 8 rows in those sessions would have been flagged. Each session, and the answer run, held the shared lock from start to finish.
- **Sessions of record.**

  | Session | Invocation | load1 before session (waited) | load1 over its blocks | Flagged rows |
  |---|---|---|---|---|
  | webgpu+iso, with the per-backend files | 20261221T220107Z-61b4 | 3.73 (4 min) | 3.73–5.45 | 0 of 67 |
  | wasm+iso (disk) | 20261221T221356Z-af86, now under `replaced` | 3.31 (6.5 min) | 4.17–4.92 | 0 of 32 |
  | wasm, S2 only (scope addition) | 20261221T222723Z-8fae | 3.50 (3 min) | 3.70–4.46 | 0 of 8 |
  | wasm+iso (network), first | 20261221T223953Z-5b01, now under `replaced` | 3.93 (4 min) | 3.93–5.66 | 5 of 32 |
  | wasm+iso (network), re-run, **of record** | 20261221T230743Z-f644 | 3.53 (0 min) | 3.53–4.85 | 0 of 32 |
  | answers: llm_small cold / warm | 20261221T225255Z-0762 | 3.78 (2 min) / 3.60 (0.5 min) | 2.73–3.94 (threshold 4) | 0 of 10 |
  | answers: llm_main cold / warm | 20261221T225255Z-0762 | 2.86 (0 min) / 3.18 (0.5 min) | 2.41–3.86 (threshold 4) | 0 of 10 |

- **The re-run.** Ruling 5(c) asks for one network session, and it was run twice. In the first run, all 5 flagged rows came from the ColBERT model block, at load1 5.57–5.66: `load_ms`, `load_bytes`, `query_encode_ms`, `query_token_cosine_pylate` and `query_token_id_mismatch`. Two of these are deciding inputs, `load_ms` and the cosine, and load affects neither (the cosine is 0.9947 in both runs). The session was re-run once, with 0 flagged rows. The re-run is of record because the harness always keeps the latest session, and the first run is kept under `replaced`. Their deciding timings agree within 7%: R30 2,042 vs 2,169 ms, R20 1,358 vs 1,338 ms, LI2 1,030 vs 1,059 ms, E2 query 4.25 vs 4.33 ms. Retrieval plus fusion was 1.5 vs 1.8 ms. Network load times differed several-fold with CDN speed, but no threshold applies to them. The disk session (b2) agrees as well, with R30 at 2,030 ms. Using the first run would have made the decision provisional but would not have changed it.
- **Robustness.** No gate flips unless a timing moves by at least 1.7×. The closest are W2's first token (5.19 s against 3 s) and R30 on WASM (2,169 ms against 4,000 ms, 1.84×). The isolation gain is 72% against the 20% needed. The tightest margin anywhere is the byte cap (92.3 MB against 100 MB), and load cannot change it.

## Scope additions and what was not re-measured

- **A plain-WASM S2 session** (20261221T222723Z-8fae) gives the isolation gate a baseline on the same `block_start` basis. Ruling 4 forbids comparing new rows with Task 2's `block_end` rows.
- **The network wasm+iso session was run twice** (see above).
- **The plain WebGPU session is still Task 2's** (`legacy-1`, `block_end`, every row flagged). Isolation is on, so no gate reads it and it was not re-measured; its column is context only.

## On-device answers: method and observations

- **Setup.** WebLLM 0.2.89 with its prebuilt `v0_2_87` model libraries. The weights, the libraries (commit-pinned on raw.githubusercontent.com) and every file are pinned in `models.lock.json`. Settings: context window 4096, temperature 0, `max_tokens` 400, `response_format` `json_object` with the draft claims schema `{claims:[{text, chunk_id, quote}], refuse, need_more}`, and Qwen3 with `enable_thinking: false`. Each run is under `/iso/` (COOP + COEP) in a persistent Chrome profile, with weights in the Cache API.
- **Questions.** The first 10 spike queries, each given its top-6 chunks by the Python cross-encoder score. One uncounted warm-up question runs before the 10 timed ones.
- **Cold download.** `llm_small` downloaded 704.4 MB in 78.2 s and `llm_main` 986.6 MB in 93.3 s. Hosts: huggingface.co and us.aws.cdn.hf.co for the weights, raw.githubusercontent.com for the model library. Warm loads took 1.9 s and 2.2 s.
- **Speed.** Prefill runs at about 430 tokens/s for the 1B model and about 290 tokens/s for the 1.7B model (p50); decode runs at about 48 and 24 tokens/s. A 3 s first token would need prompts of roughly 850–1,300 tokens, well short of 6 chunks. That would be a design change, not a G1 option.
- **Observations for Task 21, Task 26 and G3 (none of these decides G1):**
  - None of the claims' quotes passed the strict verbatim check. In one inspected case, the model changed a sentence's final ":" to ".".
  - The models often copied chunk ids with their square brackets, because that is how the prompt writes them.
  - Qwen3 emits an empty `<think></think>` block even with thinking off. It is stripped before parsing, but its tokens count towards the output.

## Licences and attribution

- **Shipped models.** Retrieval uses `embedder_alt` (Snowflake/snowflake-arctic-embed-xs, Apache-2.0) and the reranker (Xenova/ms-marco-MiniLM-L-6-v2, Apache-2.0). ColBERT (mixedbread-ai/mxbai-edge-colbert-v0-17m, Apache-2.0) is used offline only. E1 (Xenova/bge-small-en-v1.5, MIT) is pinned but not chosen.
- **Answer models, measured but not offered (W0).** `llm_main` is Qwen3-1.7B (Apache-2.0). `llm_small` is Llama 3.2 1B Instruct, under the Llama 3.2 Community License. Its required attribution, verbatim:

  > Llama 3.2 is licensed under the Llama 3.2 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved.

  The lock records the licence text (commit-pinned URL and sha256) and the display notice "Built with Llama". If `llm_small` is ever offered, the model picker label must carry that notice. Under the copy rule it may not appear in the page `<title>`, meta description, `h1`/`h2` or the README hero; a picker label or footer is allowed.

## Hosts and open points

- **Evidence mode.** The hosts are huggingface.co and us.aws.cdn.hf.co. The second is the regional CDN host that Hugging Face's redirect picked for the measuring machine. Visitors elsewhere may be redirected to a different CDN host, which a strict `connect-src` built from this list would block. The CSP task should either allow the CDN host family or serve the model files from the site's own origin.
- **Answer-model hosts.** `allowed_hosts.llm` lists every host the answer models' downloads contacted (ruling 6). It is recorded even though `llm.offer` is empty, and the app should add these hosts only when an answer model is offered.
- **Re-checking the 1-bit file.** If Task 8's corpus re-measure changes the 1-bit file size, S3's size check runs again. LI1 already fails on overlap, so S3 stays offline whatever the size.

The tables below are generated from `docs/decisions/0001-browser-spike.json`; do not edit them by hand.

<!-- generated by: python -m inforce.browser_config --record (do not edit) -->

### Device and versions

- Device: M1 Pro 16 GB; macOS 26.6.2
- Browser: Google Chrome 159.0.8154.110 (Playwright channel "chrome", headed)
- Answers browser: Google Chrome 159.0.8154.110 (Playwright channel "chrome", headed, persistent profile)
- Transformers.js 4.3.2, onnxruntime-web 1.31.0-dev.20260914-8d85527a0, WebLLM 0.2.89

### Sessions of record

| Session | Invocation | Measured (UTC) | Models from | load1 basis | Gates | Runs | load_max | load1 before session | Waited (min) | ORT threads | crossOriginIsolated |
|---|---|---|---|---|---|---|---|---|---|---|---|
| webgpu | legacy-1 | – | network | block_end | S1,S2,S3 | 30 | 4 | 24.69 | 30 | 1 | False |
| wasm | 20261221T222723Z-8fae | 2026-12-21T22:38:04.919Z | disk | block_start | S2 | 30 | 4.5 | 3.5 | 3 | 1 | False |
| webgpu+iso | 20261221T220107Z-61b4 | 2026-12-21T22:11:08.190Z | disk | block_start | S1,S2,S3 | 30 | 5.5 | 3.73 | 4 | 4 | True |
| wasm+iso | 20261221T230743Z-f644 | 2026-12-21T23:13:33.870Z | network | block_start | S1,S2,S3 | 30 | 5 | 3.53 | 0 | 4 | True |

The isolation gate reads wasm and wasm+iso; with isolation on, S1–S3 read webgpu+iso and wasm+iso. No gate reads webgpu; its column below is context only (see its load1 basis).

### Measurements

Cells: timings `p50 / p95` (ms), quality `p50 / p95 / mean`, then `[n; load1]`, where load1 is sampled at the start of the block (at its end in a `block_end` session); ⚑ marks a row measured at load1 at or above its session's load_max (4 when the session records none).

| Gate | Option | File | Metric | webgpu | wasm | webgpu+iso | wasm+iso |
|---|---|---|---|---|---|---|---|
| S1 | E1 | q8 (pinned) | query_embed_ms | 84.8 / 94.4 [n=30; 22.71 ⚑] | – | 66.1 / 76.0 [n=30; 4.55] | 12.4 / 23.3 [n=30; 4.85] |
| S1 | E1 | q8 (pinned) | chunk_cosine_python | 0.9986 / 0.9990 / mean 0.9986 [n=200; 10.13 ⚑] | – | 0.9986 / 0.9990 / mean 0.9986 [n=200; 4.55] | 0.9989 / 0.9997 / mean 0.9989 [n=200; 4.85] |
| S1 | E1 | q8 (pinned) | query_cosine_python | 0.9998 / 1.0000 / mean 0.9994 [n=30; 22.71 ⚑] | – | 0.9998 / 1.0000 / mean 0.9994 [n=30; 4.55] | 1.0000 / 1.0000 / mean 0.9998 [n=30; 4.85] |
| S1 | E1 | q8 (pinned) | retrieval_fusion_ms | 2.1 / 4.9 [n=30; 10.13 ⚑] | – | 1.9 / 4.9 [n=30; 5.35] | 1.8 / 3.0 [n=30; 4.68] |
| S1 | E1 | q8 (pinned) | chunk_embed_ms | 474 / 522 [n=200; 10.13 ⚑] | – | 209 / 233 [n=200; 4.55] | 125 / 152 [n=200; 4.85] |
| S1 | E1 | q8 (pinned) | load_ms | 7,269 [n=1; 23.99 ⚑] | – | 2,244 [n=1; 3.73] | 27,201 [n=1; 3.53] |
| S1 | E1 | fp16 (variant) | query_embed_ms | 15.1 / 31.2 [n=30; 9.81 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | chunk_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=200; 9.91 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | query_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 9.81 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | query_cosine_python_pinned | 0.9961 / 0.9969 / mean 0.9959 [n=30; 9.81 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | retrieval_fusion_ms | 1.8 / 4.3 [n=30; 9.91 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | chunk_embed_ms | 30.3 / 33.8 [n=200; 9.91 ⚑] | – | – | – |
| S1 | E1 | fp16 (variant) | load_ms | 8,243 [n=1; 9.81 ⚑] | – | – | – |
| S1 | E1 | fp16 (webgpu) | query_embed_ms | – | – | 15.0 / 21.3 [n=30; 5.08] | – |
| S1 | E1 | fp16 (webgpu) | chunk_cosine_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=200; 5.08] | – |
| S1 | E1 | fp16 (webgpu) | query_cosine_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.08] | – |
| S1 | E1 | fp16 (webgpu) | query_cosine_python_pinned | – | – | 0.9961 / 0.9969 / mean 0.9959 [n=30; 5.08] | – |
| S1 | E1 | fp16 (webgpu) | retrieval_fusion_ms | – | – | 1.6 / 2.6 [n=30; 4.76] | – |
| S1 | E1 | fp16 (webgpu) | chunk_embed_ms | – | – | 30.6 / 33.0 [n=200; 5.08] | – |
| S1 | E1 | fp16 (webgpu) | load_ms | – | – | 1,404 [n=1; 5.35] | – |
| S1 | E2 | q8 (pinned) | query_embed_ms | 35.9 / 40.4 [n=30; 9.27 ⚑] | – | 26.9 / 32.1 [n=30; 4.76] | 4.3 / 9.4 [n=30; 4.75] |
| S1 | E2 | q8 (pinned) | chunk_cosine_python | 0.9995 / 0.9998 / mean 0.9995 [n=200; 6.86 ⚑] | – | 0.9995 / 0.9998 / mean 0.9995 [n=200; 4.76] | 0.9997 / 1.0000 / mean 0.9997 [n=200; 4.75] |
| S1 | E2 | q8 (pinned) | query_cosine_python | 1.0000 / 1.0000 / mean 0.9998 [n=30; 9.27 ⚑] | – | 1.0000 / 1.0000 / mean 0.9998 [n=30; 4.76] | 1.0000 / 1.0000 / mean 0.9999 [n=30; 4.75] |
| S1 | E2 | q8 (pinned) | retrieval_fusion_ms | 1.7 / 3.6 [n=30; 6.86 ⚑] | – | 1.9 / 3.9 [n=30; 5.45] | 1.8 / 3.0 [n=30; 4.69] |
| S1 | E2 | q8 (pinned) | chunk_embed_ms | 235 / 257 [n=200; 6.86 ⚑] | – | 105 / 121 [n=200; 4.76] | 62.6 / 71.9 [n=200; 4.75] |
| S1 | E2 | q8 (pinned) | load_ms | 3,247 [n=1; 9.27 ⚑] | – | 573 [n=1; 4.76] | 14,099 [n=1; 4.68] |
| S1 | E2 | fp16 (variant) | query_embed_ms | 8.6 / 10.4 [n=30; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | chunk_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=200; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | query_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | query_cosine_python_pinned | 0.9976 / 0.9981 / mean 0.9974 [n=30; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | retrieval_fusion_ms | 1.6 / 4.2 [n=30; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | chunk_embed_ms | 16.0 / 17.6 [n=200; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (variant) | load_ms | 5,390 [n=1; 6.43 ⚑] | – | – | – |
| S1 | E2 | fp16 (webgpu) | query_embed_ms | – | – | 8.2 / 12.8 [n=30; 5.45] | – |
| S1 | E2 | fp16 (webgpu) | chunk_cosine_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=200; 5.45] | – |
| S1 | E2 | fp16 (webgpu) | query_cosine_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.45] | – |
| S1 | E2 | fp16 (webgpu) | query_cosine_python_pinned | – | – | 0.9976 / 0.9981 / mean 0.9974 [n=30; 5.45] | – |
| S1 | E2 | fp16 (webgpu) | retrieval_fusion_ms | – | – | 1.5 / 2.3 [n=30; 5.33] | – |
| S1 | E2 | fp16 (webgpu) | chunk_embed_ms | – | – | 16.1 / 17.5 [n=200; 5.45] | – |
| S1 | E2 | fp16 (webgpu) | load_ms | – | – | 995 [n=1; 5.45] | – |
| S1 | bm25 | – | bm25_top30_match_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 24.69 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 3.73] | 1.0000 / 1.0000 / mean 1.0000 [n=30; 3.53] |
| S2 | R30 | q8 (pinned) | pairs_ms | 8,730 / 9,364 [n=30; 20.48 ⚑] | 7,819 / 8,020 [n=30; 3.7] | 2,406 / 2,658 [n=30; 5.33] | 2,169 / 2,511 [n=30; 4.47] |
| S2 | R30 | q8 (pinned) | top8_overlap_python | 1.0000 / 1.0000 / mean 0.9750 [n=30; 20.48 ⚑] | 1.0000 / 1.0000 / mean 0.9750 [n=30; 3.7] | 1.0000 / 1.0000 / mean 0.9750 [n=30; 5.33] | 1.0000 / 1.0000 / mean 0.9750 [n=30; 4.47] |
| S2 | R30 | q8 (pinned) | score_max_abs_diff_python | 0.2131 / 0.3333 / mean 0.2274 [n=30; 20.48 ⚑] | 0.1686 / 0.2903 / mean 0.1853 [n=30; 3.7] | 0.2131 / 0.3333 / mean 0.2274 [n=30; 5.33] | 0.1686 / 0.2903 / mean 0.1853 [n=30; 4.47] |
| S2 | R30 | fp16 (variant) | pairs_ms | 305 / 321 [n=30; 9.48 ⚑] | – | – | – |
| S2 | R30 | fp16 (variant) | top8_overlap_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 9.48 ⚑] | – | – | – |
| S2 | R30 | fp16 (variant) | top8_overlap_python_pinned | 1.0000 / 1.0000 / mean 0.9833 [n=30; 9.48 ⚑] | – | – | – |
| S2 | R30 | fp16 (variant) | score_max_abs_diff_python | 0.0495 / 0.0677 / mean 0.0487 [n=30; 9.48 ⚑] | – | – | – |
| S2 | R30 | fp16 (webgpu) | pairs_ms | – | – | 303 / 309 [n=30; 5.28] | – |
| S2 | R30 | fp16 (webgpu) | top8_overlap_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.28] | – |
| S2 | R30 | fp16 (webgpu) | top8_overlap_python_pinned | – | – | 1.0000 / 1.0000 / mean 0.9833 [n=30; 5.28] | – |
| S2 | R30 | fp16 (webgpu) | score_max_abs_diff_python | – | – | 0.0495 / 0.0677 / mean 0.0487 [n=30; 5.28] | – |
| S2 | R20 | q8 (pinned) | pairs_ms | 4,695 / 5,180 [n=30; 12.72 ⚑] | 5,129 / 5,266 [n=30; 4.46] | 1,466 / 1,577 [n=30; 5.17] | 1,338 / 1,410 [n=30; 4.84] |
| S2 | R20 | q8 (pinned) | top8_overlap_python | 1.0000 / 1.0000 / mean 0.9792 [n=30; 12.72 ⚑] | 1.0000 / 1.0000 / mean 0.9833 [n=30; 4.46] | 1.0000 / 1.0000 / mean 0.9792 [n=30; 5.17] | 1.0000 / 1.0000 / mean 0.9833 [n=30; 4.84] |
| S2 | R20 | q8 (pinned) | score_max_abs_diff_python | 0.2020 / 0.3259 / mean 0.2164 [n=30; 12.72 ⚑] | 0.1641 / 0.3087 / mean 0.1827 [n=30; 4.46] | 0.2020 / 0.3259 / mean 0.2164 [n=30; 5.17] | 0.1641 / 0.3087 / mean 0.1827 [n=30; 4.84] |
| S2 | R20 | fp16 (variant) | pairs_ms | 209 / 211 [n=30; 9.04 ⚑] | – | – | – |
| S2 | R20 | fp16 (variant) | top8_overlap_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 9.04 ⚑] | – | – | – |
| S2 | R20 | fp16 (variant) | top8_overlap_python_pinned | 1.0000 / 1.0000 / mean 0.9917 [n=30; 9.04 ⚑] | – | – | – |
| S2 | R20 | fp16 (variant) | score_max_abs_diff_python | 0.0473 / 0.0657 / mean 0.0462 [n=30; 9.04 ⚑] | – | – | – |
| S2 | R20 | fp16 (webgpu) | pairs_ms | – | – | 206 / 208 [n=30; 5.32] | – |
| S2 | R20 | fp16 (webgpu) | top8_overlap_python | – | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.32] | – |
| S2 | R20 | fp16 (webgpu) | top8_overlap_python_pinned | – | – | 1.0000 / 1.0000 / mean 0.9917 [n=30; 5.32] | – |
| S2 | R20 | fp16 (webgpu) | score_max_abs_diff_python | – | – | 0.0473 / 0.0657 / mean 0.0462 [n=30; 5.32] | – |
| S2 | model | q8 (pinned) | load_ms | 2,929 [n=1; 7.52 ⚑] | 1,696 [n=1; 3.7] | 435 [n=1; 5.33] | 4,126 [n=1; 4.69] |
| S2 | model | fp16 (variant) | load_ms | 14,201 [n=1; 10.57 ⚑] | – | – | – |
| S2 | model | fp16 (webgpu) | load_ms | – | – | 1,003 [n=1; 5.27] | – |
| S3 | model | int8 (pinned) | query_token_cosine_pylate | 0.9947 / 0.9999 / mean 0.9938 [n=320; 6.56 ⚑] | – | 0.9947 / 0.9999 / mean 0.9938 [n=320; 4.97] | 0.9947 / 0.9999 / mean 0.9938 [n=320; 4.23] |
| S3 | model | int8 (pinned) | query_encode_ms | 42.5 / 62.1 [n=30; 6.56 ⚑] | – | 35.5 / 39.6 [n=30; 4.97] | 2.1 / 4.4 [n=30; 4.23] |
| S3 | model | int8 (pinned) | load_ms | 24,325 [n=1; 6.56 ⚑] | – | 593 [n=1; 4.97] | 26,098 [n=1; 4.78] |
| S3 | model | fp32 (variant) | query_token_cosine_pylate | 1.0000 / 1.0000 / mean 1.0000 [n=320; 13.46 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=320; 5.44] | – |
| S3 | model | fp32 (variant) | query_encode_ms | 17.7 / 29.1 [n=30; 13.46 ⚑] | – | 17.3 / 21.0 [n=30; 5.44] | – |
| S3 | model | fp32 (variant) | load_ms | 21,081 [n=1; 13.46 ⚑] | – | 1,560 [n=1; 5.44] | – |
| S3 | LI1 | int8 (pinned) | encode_maxsim50_ms | 42.6 / 49.6 [n=30; 6.67 ⚑] | – | 36.9 / 44.1 [n=30; 4.97] | 3.9 / 6.0 [n=30; 4.23] |
| S3 | LI1 | int8 (pinned) | top10_overlap_1bit_vs_fp32 | 0.5000 / 0.8100 / mean 0.4567 [n=30; 6.67 ⚑] | – | 0.5000 / 0.8100 / mean 0.4567 [n=30; 4.97] | 0.5000 / 0.7550 / mean 0.4567 [n=30; 4.23] |
| S3 | LI1 | fp32 (variant) | encode_maxsim50_ms | 19.1 / 21.6 [n=30; 13.46 ⚑] | – | 19.3 / 20.9 [n=30; 5.44] | – |
| S3 | LI1 | fp32 (variant) | top10_overlap_1bit_vs_fp32 | 0.5000 / 0.8000 / mean 0.4533 [n=30; 13.46 ⚑] | – | 0.5000 / 0.8000 / mean 0.4533 [n=30; 5.44] | – |
| S3 | LI2 | int8 (pinned) | encode30_maxsim_ms | 3,181 / 3,476 [n=30; 6.29 ⚑] | – | 1,230 / 1,334 [n=30; 4.97] | 1,059 / 1,284 [n=30; 4.23] |
| S3 | LI2 | int8 (pinned) | top10_overlap_vs_fp32 | 0.8500 / 1.0000 / mean 0.8500 [n=30; 6.29 ⚑] | – | 0.8500 / 1.0000 / mean 0.8500 [n=30; 4.97] | 0.9000 / 1.0000 / mean 0.8500 [n=30; 4.23] |
| S3 | LI2 | fp32 (variant) | encode30_maxsim_ms | 352 / 407 [n=30; 14.67 ⚑] | – | 325 / 362 [n=30; 5.08] | – |
| S3 | LI2 | fp32 (variant) | top10_overlap_vs_fp32 | 1.0000 / 1.0000 / mean 1.0000 [n=30; 14.67 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.08] | – |

### On-device answers (WebGPU)

| Model | Cold download | Cold load | Warm load | Prompt tokens (max) | Output tokens (max) | First token p50 / p95 | Total p50 / p95 | Schema-valid | Stopped at 400 | load1 flagged |
|---|---|---|---|---|---|---|---|---|---|---|
| llm_small (Llama-3.2-1B-Instruct-q4f16_1-MLC) | 704.4 MB | 78.2 s | 1.9 s | 2318 | 400 | 5.19 / 5.50 s | 13.33 / 13.82 s | 3/10 | 7 | 0 |
| llm_main (Qwen3-1.7B-q4f16_1-MLC) | 986.6 MB | 93.3 s | 2.2 s | 2415 | 396 | 8.28 / 8.52 s | 19.52 / 24.88 s | 9/10 | 1 | 0 |

### Sizes and the 100 MB cap

| Model file | Bytes | MB |
|---|---|---|
| colbert@fp32 | 71,576,630 | 71.6 |
| colbert@int8 | 20,834,421 | 20.8 |
| embedder@fp16 | 67,461,657 | 67.5 |
| embedder@q8 | 34,726,871 | 34.7 |
| embedder_alt@fp16 | 46,011,705 | 46.0 |
| embedder_alt@q8 | 23,686,811 | 23.7 |
| reranker@fp16 | 46,322,775 | 46.3 |
| reranker@q8 | 23,856,961 | 23.9 |

| Data file (gzip -9) | Bytes |
|---|---|
| chunks.json | 706,208 |
| bm25.bin | 836,891 |
| bm25-vocab.json | 39,083 |
| dense_embedder.bin | 517,902 |
| dense_embedder_alt.bin | 526,250 |
| colbert_1bit.bin | 848,970 |
| spike_js | 161,524 |
| answer_js | 2,175,032 |
| ort/ort-wasm-simd-threaded.asyncify.mjs | 19,285 |
| ort/ort-wasm-simd-threaded.asyncify.wasm | 6,596,786 |

Per-visit automatic download for evidence mode, as decided (ruling 2: embedder + reranker + late-interaction files; cap 100 MB = 100,000,000 bytes):

| Backend | Embedder | Reranker | Late interaction | Total | Under cap |
|---|---|---|---|---|---|
| webgpu | embedder_alt@fp16 46.0 MB | reranker@fp16 46.3 MB | none (offline) | 92.3 MB | yes |
| wasm | embedder_alt@q8 23.7 MB | reranker@q8 23.9 MB | none (offline) | 47.5 MB | yes |

### Decision per gate

#### isolation: on

| Option | Backend | Pass | Checks |
|---|---|---|---|
| COOP+COEP | wasm | yes | ✓ cross-encoder R30 p50 7819 ms plain -> 2169 ms isolated (+72.3% faster; needs >= 20%)<br>✓ wasm-iso (invocation 20261221T230743Z-f644) loaded every retrieval model from the network under COOP + COEP; llm_main, llm_small downloaded under isolation too |

#### S1: embedder_alt

| Option | Backend | Pass | Checks |
|---|---|---|---|
| E1 | webgpu | no | ✓ [fp16] chunk cosine vs Python mean 1.0000 (>= 0.99; n=200)<br>✓ query embed p50 15.0 ms (<= 50)<br>✓ retrieval + fusion p50 1.6 ms (<= 150)<br>✓ fp16 vs pinned q8 chunk cosine (Python) mean 0.9974 (>= 0.99)<br>✗ download embedder@fp16 67.5 MB + reranker@fp16 46.3 MB = 113.8 MB (<= 100.0 MB) |
| E1 | wasm | yes | ✓ [q8] chunk cosine vs Python mean 0.9989 (>= 0.99; n=200)<br>✓ query embed p50 12.4 ms (<= 150)<br>✓ retrieval + fusion p50 1.8 ms (<= 300)<br>✓ download embedder@q8 34.7 MB + reranker@q8 23.9 MB = 58.6 MB (<= 100.0 MB) |
| E2 | webgpu | yes | ✓ [fp16] chunk cosine vs Python mean 1.0000 (>= 0.99; n=200)<br>✓ query embed p50 8.2 ms (<= 50)<br>✓ retrieval + fusion p50 1.5 ms (<= 150)<br>✓ fp16 vs pinned q8 chunk cosine (Python) mean 0.9983 (>= 0.99)<br>✓ download embedder_alt@fp16 46.0 MB + reranker@fp16 46.3 MB = 92.3 MB (<= 100.0 MB) |
| E2 | wasm | yes | ✓ [q8] chunk cosine vs Python mean 0.9997 (>= 0.99; n=200)<br>✓ query embed p50 4.3 ms (<= 150)<br>✓ retrieval + fusion p50 1.8 ms (<= 300)<br>✓ download embedder_alt@q8 23.7 MB + reranker@q8 23.9 MB = 47.5 MB (<= 100.0 MB) |

#### S2: depth 30

| Option | Backend | Pass | Checks |
|---|---|---|---|
| R30 | webgpu | yes | ✓ [fp16] 30 pairs p50 303 ms (<= 1000)<br>✓ top-8 overlap with Python p50 1.000 (mean 1.000; >= 0.9) |
| R30 | wasm | yes | ✓ [q8] 30 pairs p50 2169 ms (<= 4000)<br>✓ top-8 overlap with Python p50 1.000 (mean 0.975; >= 0.9) |

#### S3: offline
LI0: measured offline only; the app never names it (pre-flight M5).

| Option | Backend | Pass | Checks |
|---|---|---|---|
| LI1 | webgpu | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ 1-bit file 0.85 MB gzip (<= 4 MB)<br>✗ 1-bit vs fp32 top-10 overlap p50 0.500 (mean 0.457; >= 0.8)<br>✓ encode + MaxSim over 50 p50 36.9 ms (<= 150)<br>✗ download embedder_alt + reranker 92.3 MB + late-interaction files 21.7 MB = 114.0 MB (<= 100.0 MB) |
| LI1 | wasm | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ 1-bit file 0.85 MB gzip (<= 4 MB)<br>✗ 1-bit vs fp32 top-10 overlap p50 0.500 (mean 0.457; >= 0.8)<br>✓ encode + MaxSim over 50 p50 3.9 ms (<= 500)<br>✓ download embedder_alt + reranker 47.5 MB + late-interaction files 21.7 MB = 69.2 MB (<= 100.0 MB) |
| LI2 | webgpu | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✗ encode 30 + MaxSim p50 1230 ms (<= 500)<br>✗ download embedder_alt + reranker 92.3 MB + late-interaction files 20.8 MB = 113.2 MB (<= 100.0 MB) |
| LI2 | wasm | yes | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ encode 30 + MaxSim p50 1059 ms (<= 2000)<br>✓ download embedder_alt + reranker 47.5 MB + late-interaction files 20.8 MB = 68.4 MB (<= 100.0 MB) |

#### S4: W0 (no on-device answers)

| Option | Backend | Pass | Checks |
|---|---|---|---|
| W1 | webgpu | no | ✓ llm_main cached: warm load 2.2 s<br>✓ 6-chunk prompt max 2415 tokens (<= 3696)<br>✓ output max 396 tokens (<= 400)<br>✗ first token p50 8.28 s (<= 3 s)<br>✗ total p50 19.52 s (<= 15 s)<br>✓ schema-valid JSON 9/10 (>= 8) |
| W2 | webgpu | no | ✓ llm_small cached: warm load 1.9 s<br>✓ 6-chunk prompt max 2318 tokens (<= 3696)<br>✓ output max 400 tokens (<= 400)<br>✗ first token p50 5.19 s (<= 3 s)<br>✓ total p50 13.33 s (<= 15 s)<br>✗ schema-valid JSON 3/10 (>= 8) |


### Hosts

- Evidence mode: huggingface.co, us.aws.cdn.hf.co
- Answer-model downloads (recorded; not used, no answer model is offered): huggingface.co, raw.githubusercontent.com, us.aws.cdn.hf.co

<!-- end generated -->
