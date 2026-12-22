# 0001: Browser spike (gate G1)

Labels: gate G1 is this decision. Its parts are S1 (embedder: E1 `embedder`, E2 `embedder_alt`), S2 (reranker: R20 or R30, reranking depth 20 or 30), S3 (late interaction: LI1 a 1-bit index in the browser, LI2 encoding on the fly in the browser, LI0 offline only) and S4 (on-device answers: W1 `llm_main`, W2 `llm_small`, W0 none).

**Status: decided 2026-12-22, revised the same day.** The config did not change; the revision changed how parts of it are worked out. It is not provisional, and `decide()` now enforces the load rule itself (see "Load on a shared machine").

G1 is the decision this record makes from the spike's measurements: which models and options the browser app uses.

**S4 chose W0: there are no on-device answers in release 1.** Per G1, the on-device answer feature is not built and the owner is told.
- **Why both models fail.** Neither gets its first token within 3 s. The first token arrives within 10 ms of WebLLM finishing prefill, and the 6-chunk prompts are 2,031–2,415 tokens long. On this machine that takes 4.5–5.7 s for the 1B model and 7.2–8.6 s for the 1.7B model.
- **For later.** A top-3 prompt and a cap on quote length would change the product, so they are not G1 options.

RBI text appears in this record and its results file only as contents-table headings (used as queries) and chunk ids. Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI.

## Decision

| Gate | Chosen | Measured reason |
|---|---|---|
| Isolation | **on** (COOP `same-origin` + COEP `credentialless`) | The WASM cross-encoder takes 7,819 ms for 30 pairs (p50) without isolation and 2,169 ms with it, 72.3% faster (20% needed). Under isolation, every retrieval model loaded from the network with no CSP violation, and both answer models downloaded too. |
| S1 embedder | **E2** `embedder_alt` (snowflake-arctic-embed-xs) | **E1 is rejected on its q8 WebGPU query embed: 66.1 ms against 50 ms, measured at load1 4.55.** It passes everything else on both backends, and fits the cap at 89.9 MB. A quiet re-check would be worth doing later: a run 1.32× faster would flip S1 to E1. E2 uses its pinned q8 file on both backends. Its chunk cosine against Python is 0.9995 on WebGPU and 0.9997 on WASM. Query embedding takes 26.9 ms and 4.3 ms; retrieval plus fusion takes 1.9 ms and 1.8 ms. The per-visit download totals 78.9 MB and 56.4 MB. |
| S2 reranker | **R30**: depth 30, no progressive rendering | 30 pairs take 303 ms on WebGPU (its fp16 file) and 2,169 ms on WASM with isolation. Top-8 overlap with Python has p50 1.0 on both. |
| S3 late interaction | **LI0, offline only** (`"offline"`) | LI1 fails the 1-bit vs fp32 top-10 overlap on both backends: p50 0.50, mean 0.457, against 0.8 needed. The same scheme in Python gives 0.45, so the browser is not the cause. LI1 also fails the cap on WebGPU (100.6 MB). LI2 fails on WebGPU: encoding 30 and MaxSim take 1,230 ms against 500 ms, because ColBERT has no per-backend file and runs int8. It fits the cap there (99.7 MB) and passes on WASM (1,059 ms), but an option must pass on both backends. The app never uses the term. |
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
    "evidence": ["https://huggingface.co", "https://*.huggingface.co", "https://*.hf.co"],
    "llm": ["https://huggingface.co", "https://*.huggingface.co", "https://*.hf.co", "https://raw.githubusercontent.com"]
  },
  "provisional": false,
  "provisional_reason": null
}
```

CI checks that this file is exactly `decide()` of the committed results, and that the generated block below is exactly `render()` of them (`tests/test_decision_record.py`).

## Model files per backend

- **The reranker** is the only role with a per-backend file. On WebGPU, when the adapter reports `shader-f16`, it loads the fp16 file pinned under `webgpu` in `models.lock.json`; otherwise it loads the pinned q8 file. The q8 file is dynamically quantised (`MatMulInteger`) and takes 2,406 ms for 30 pairs on WebGPU, against 303 ms in fp16.
- **WebGPU devices without `shader-f16`** should route to isolated WASM. There the q8 reranker took 2,169 ms, faster than the 2,406 ms it took on WebGPU.
- **The embedders** use their pinned q8 file on both backends. The offline dense index is built from that same file, so queries and index no longer mix fp16 and q8. Their fp16 files stay in the lock as variants: measured, not shipped. Against the q8 files, those fp16 files gave a mean chunk cosine of 0.9974 (E1) and 0.9983 (E2) in Python (`cross_dtype`, now context only).
- **ColBERT** uses its hosted int8 file everywhere.

## The 100 MB cap

The cap covers everything evidence mode downloads automatically per visit, for the backend in use:
- the model files;
- the ORT runtime (6,616,071 bytes gzip);
- the data and index files: chunks, BM25 and the chosen embedder's dense index, plus the 1-bit file for LI1;
- the page JS (161,524 bytes gzip, the spike's page standing in for the app's).

MB means 10^6 bytes, and exactly 100 MB passes. The answer models and their page JS (2,175,032 bytes gzip) load only after a consent click, so they are outside the cap. `decide()` tries the options in table order:

| Option | WebGPU | WASM |
|---|---|---|
| E1 (q8) + reranker | 34,726,871 + 46,322,775 (fp16) + 6,616,071 + 2,100,084 + 161,524 = 89.9 MB | 34,726,871 + 23,856,961 (q8) + 6,616,071 + 2,100,084 + 161,524 = 67.5 MB |
| **E2 (q8) + reranker** | 23,686,811 + 46,322,775 + 6,616,071 + 2,108,432 + 161,524 = **78.9 MB** | 23,686,811 + 23,856,961 + 6,616,071 + 2,108,432 + 161,524 = **56.4 MB** |
| E2 + LI1 (ColBERT int8 20,834,421 + 1-bit file 848,970) | 100.6 MB (over) | 78.1 MB |
| E2 + LI2 (ColBERT int8) | 99.7 MB | 77.3 MB |

The spike's data covers 1,717 research chunks. The app's build-time `test_size_cap` is to enforce this same full total on the real app build once the full corpus is in (see the `TODO` in `inforce/browser_config.py`).

## Load on a shared machine

- **Calibration.** One idle run covered all four sessions with N = 5 and no per-block wait, holding the shared measure lock throughout. The load average before each session, after its wait, was below 4 every time: webgpu 3.52 (waited 1.5 min), wasm 3.51 (7 min), webgpu+iso 3.41 (0 min) and wasm+iso 3.94 (0.5 min). Raising the threshold was therefore allowed. Within the sessions, load1 rose to 9.04 on webgpu (mean 6.78, with ambient load from other projects at the same time), 4.18 on wasm (1 ORT thread), 5.42 on webgpu+iso and 4.98 on wasm+iso.
- **Thresholds chosen.** Every session waits for load1 below 4 before it starts (`SPIKE_START_MAX=4`, 30 min budget). Each block then waits up to 90 s for load1 below the session's `SPIKE_LOAD_MAX`, which sits just above that session's own calibrated peak: 5.5 for webgpu+iso, 5 for wasm+iso and 4.5 for plain wasm. With a flat threshold of 4, 64 of 67, 29 of 32 and 3 of 8 rows in those sessions would have been flagged. Each session, and the answer run, held the shared lock from start to finish.
- **The rule, enforced.** `decide()` marks the decision provisional in two cases:
  - a session of record, or an answer model's warm run, raised `load_max` above 4 but started at load1 at or above its `start_max`. The three raised sessions started at 3.73, 3.50 and 3.53; the answer runs kept `load_max` at 4.
  - a deciding timing row ran at load1 at or above its session's `load_max`. None did. Cosines, overlaps and the `load_ms` presence check do not count, because load does not move them.
- **Sessions of record.**

  | Session | Invocation | load1 before session (waited) | load1 over its blocks | Flagged rows |
  |---|---|---|---|---|
  | webgpu+iso, with the per-backend files | 20261221T220107Z-61b4 | 3.73 (4 min) | 3.73–5.45 | 0 of 67 |
  | wasm+iso (disk) | 20261221T221356Z-af86, now under `replaced` | 3.31 (6.5 min) | 4.17–4.92 | 0 of 32 |
  | wasm, S2 only (extra session) | 20261221T222723Z-8fae | 3.50 (3 min) | 3.70–4.46 | 0 of 8 |
  | wasm+iso (network), first | 20261221T223953Z-5b01, now under `replaced` | 3.93 (4 min) | 3.93–5.66 | 5 of 32 |
  | wasm+iso (network), re-run, **of record** | 20261221T230743Z-f644 | 3.53 (0 min) | 3.53–4.85 | 0 of 32 |
  | answers: llm_small cold / warm | 20261221T225255Z-0762 | 3.78 (2 min) / 3.60 (0.5 min) | 2.73–3.94 (threshold 4) | 0 of 10 |
  | answers: llm_main cold / warm | 20261221T225255Z-0762 | 2.86 (0 min) / 3.18 (0.5 min) | 2.41–3.86 (threshold 4) | 0 of 10 |

- **The re-run.** The first network session had 5 flagged rows, all in the ColBERT model block at load1 5.57–5.66, and none of them a timing that decides a gate. It was re-run once, with 0 flagged rows. The re-run is of record. The first run stays under `replaced` with a `replaced_reason`. The deciding timings agree within 7%: R30 2,042 vs 2,169 ms, R20 1,358 vs 1,338 ms, LI2 1,030 vs 1,059 ms, E2 query 4.25 vs 4.33 ms. The disk session agrees too, with R30 at 2,030 ms. With either run of record, the decision is the same.
- **Robustness.** One gate is within reach of a modest timing change:
  - **S1 could flip.** If E1's q8 WebGPU query embed came in 1.32× faster (66.1 → 50 ms), S1 would choose E1.
  - **S4 cannot flip on timing alone.** W2 also fails schema validity (3 of 10), which does not depend on load, and W1 would need a first token 2.76× faster.
  - **The rest have wide margins.** R30 on WASM has 1.84×, LI2 on WebGPU 2.46×, and the isolation gain is 72% against 20%. On WebGPU the cap total is 78.9 MB against 100 MB.

## Extra measurements and what was not re-measured

- **A plain-WASM S2 session** (20261221T222723Z-8fae) gives the isolation gate a baseline on the same `block_start` basis. New rows are not compared with the first run's `block_end` rows.
- **The network wasm+iso session was run twice** (see above).
- **The isolation host check also requires no CSP violation** in the accepted isolated network session (added in the revision). None was recorded.
- **The plain WebGPU session is still the first run's** (`legacy-1`, `block_end`, every row flagged). Isolation is on, so no gate reads it and it was not re-measured; its column is context only.
- **The revision measured nothing new.** It changed the lock, `decide()`, the record and the harness, and transformed the results file without changing any measured value. The changes are listed in the results' `revisions`:
  - the embedders' WebGPU file;
  - `replaced_reason`;
  - recomputed quote counts;
  - outputs replaced by their sha256 and length.

## On-device answers: method and observations

- **Setup.** WebLLM 0.2.89 with its prebuilt `v0_2_87` model libraries. The weights, the libraries (commit-pinned on raw.githubusercontent.com) and every file are pinned in `models.lock.json`. Settings: context window 4096, temperature 0, `max_tokens` 400, `response_format` `json_object` with the draft claims schema `{claims:[{text, chunk_id, quote}], refuse, need_more}`, and Qwen3 with `enable_thinking: false`. Each run is under `/iso/` (COOP + COEP) in a persistent Chrome profile, with weights in the Cache API.
- **Questions.** The first 10 spike queries, each given its top-6 chunks by the Python cross-encoder score. One uncounted warm-up question runs before the 10 timed ones.
- **Cold download.** `llm_small` downloaded 704.4 MB in 78.2 s and `llm_main` 986.6 MB in 93.3 s. Hosts: huggingface.co and us.aws.cdn.hf.co for the weights, raw.githubusercontent.com for the model library. Warm loads took 1.9 s and 2.2 s.
- **Speed.** Prefill runs at about 430 tokens/s for the 1B model and about 290 tokens/s for the 1.7B model (p50); decode runs at about 48 and 24 tokens/s. A 3 s first token would need prompts of roughly 850–1,300 tokens.
- **Outputs.** The model outputs are not in the repo. The results keep each output's `output_sha256` and `output_len`, and the full outputs are kept outside the repo.
- **Quotes, corrected in the revision** (for the answer verifier; none of this decides G1). The first count looked up the cited chunk id with the square brackets the prompt writes around it. 15 of W1's 21 claims copied those brackets, so the count read 0. Recomputed with the brackets stripped:

  | Model | Claims (schema-valid answers) | Cite one of the 6 given chunks | Exact in the cited chunk | Exact in a different given chunk | Exact anywhere | Match after loosening | Altered |
  |---|---|---|---|---|---|---|---|
  | W1 `llm_main` | 21 (9) | 20 | 7 | 6 | 13 | 16 | 5 |
  | W2 `llm_small` | 3 (3) | 0 | 0 | 0 | 0 | 0 | 3 |

  "Loosening" means NFKC, plain quotes and dashes, and collapsed whitespace on both sides. The altered quotes include a final ":" changed to ".", a quote cut short with "...", and reworded sentences. Some quotes are exact but cite the wrong chunk, so a verifier that checks only the cited chunk would reject them.
- **Qwen3's empty think block.** Qwen3 emits an empty `<think></think>` block even with thinking off. It is stripped before parsing, but its tokens count towards the output.

## Licences and attribution

- **Shipped models.** Retrieval uses `embedder_alt` (Snowflake/snowflake-arctic-embed-xs, Apache-2.0) and the reranker (Xenova/ms-marco-MiniLM-L-6-v2, Apache-2.0). ColBERT (mixedbread-ai/mxbai-edge-colbert-v0-17m, Apache-2.0) is used offline only. E1 (Xenova/bge-small-en-v1.5, MIT) is pinned but not chosen.
- **Answer models, measured but not offered (W0).** `llm_main` is Qwen3-1.7B (Apache-2.0). `llm_small` is Llama 3.2 1B Instruct, under the Llama 3.2 Community License. Its required attribution, verbatim:

  > Llama 3.2 is licensed under the Llama 3.2 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved.

  The lock records the licence text (commit-pinned URL and sha256) and the display notice "Built with Llama". If `llm_small` is ever offered, the model picker label must carry that notice. Under the copy rule it may not appear in the page `<title>`, meta description, `h1`/`h2` or the README hero; a picker label or footer is allowed.

## Hosts and open points

- **Hosts.** `allowed_hosts` lists CSP `connect-src` sources taken from the CSP the spike ran under (`method.csp`), which recorded zero violations. It includes every source in the family of a host that was contacted.
  - Evidence mode uses the hosts of the isolated network session that the isolation check accepted: huggingface.co, and us.aws.cdn.hf.co, the regional CDN host picked for the measuring machine. This gives `https://huggingface.co`, `https://*.huggingface.co` and `https://*.hf.co`, so visitors redirected to another region's CDN host are allowed too.
  - The model files are not self-hosted. The wildcards are broad, so **the loader must verify each file's sha256 from `models.lock.json`** before use.
- **Answer-model hosts.** `allowed_hosts.llm` adds `https://raw.githubusercontent.com`. It is recorded even though `llm.offer` is empty; the app should add these sources only when an answer model is offered.
- **Re-check E1 later.** A quiet re-measure of E1's q8 WebGPU query embed could change S1 (see "Robustness").
- **Re-checking the 1-bit file.** If a re-measure on the full corpus changes the 1-bit file size, S3's size check runs again. LI1 already fails on overlap, so S3 stays offline whatever the size.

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
| S1 | E1 | fp16 (variant) | query_embed_ms | 15.1 / 31.2 [n=30; 9.81 ⚑] | – | 15.0 / 21.3 [n=30; 5.08] | – |
| S1 | E1 | fp16 (variant) | chunk_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=200; 9.91 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=200; 5.08] | – |
| S1 | E1 | fp16 (variant) | query_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 9.81 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.08] | – |
| S1 | E1 | fp16 (variant) | query_cosine_python_pinned | 0.9961 / 0.9969 / mean 0.9959 [n=30; 9.81 ⚑] | – | 0.9961 / 0.9969 / mean 0.9959 [n=30; 5.08] | – |
| S1 | E1 | fp16 (variant) | retrieval_fusion_ms | 1.8 / 4.3 [n=30; 9.91 ⚑] | – | 1.6 / 2.6 [n=30; 4.76] | – |
| S1 | E1 | fp16 (variant) | chunk_embed_ms | 30.3 / 33.8 [n=200; 9.91 ⚑] | – | 30.6 / 33.0 [n=200; 5.08] | – |
| S1 | E1 | fp16 (variant) | load_ms | 8,243 [n=1; 9.81 ⚑] | – | 1,404 [n=1; 5.35] | – |
| S1 | E2 | q8 (pinned) | query_embed_ms | 35.9 / 40.4 [n=30; 9.27 ⚑] | – | 26.9 / 32.1 [n=30; 4.76] | 4.3 / 9.4 [n=30; 4.75] |
| S1 | E2 | q8 (pinned) | chunk_cosine_python | 0.9995 / 0.9998 / mean 0.9995 [n=200; 6.86 ⚑] | – | 0.9995 / 0.9998 / mean 0.9995 [n=200; 4.76] | 0.9997 / 1.0000 / mean 0.9997 [n=200; 4.75] |
| S1 | E2 | q8 (pinned) | query_cosine_python | 1.0000 / 1.0000 / mean 0.9998 [n=30; 9.27 ⚑] | – | 1.0000 / 1.0000 / mean 0.9998 [n=30; 4.76] | 1.0000 / 1.0000 / mean 0.9999 [n=30; 4.75] |
| S1 | E2 | q8 (pinned) | retrieval_fusion_ms | 1.7 / 3.6 [n=30; 6.86 ⚑] | – | 1.9 / 3.9 [n=30; 5.45] | 1.8 / 3.0 [n=30; 4.69] |
| S1 | E2 | q8 (pinned) | chunk_embed_ms | 235 / 257 [n=200; 6.86 ⚑] | – | 105 / 121 [n=200; 4.76] | 62.6 / 71.9 [n=200; 4.75] |
| S1 | E2 | q8 (pinned) | load_ms | 3,247 [n=1; 9.27 ⚑] | – | 573 [n=1; 4.76] | 14,099 [n=1; 4.68] |
| S1 | E2 | fp16 (variant) | query_embed_ms | 8.6 / 10.4 [n=30; 6.43 ⚑] | – | 8.2 / 12.8 [n=30; 5.45] | – |
| S1 | E2 | fp16 (variant) | chunk_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=200; 6.43 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=200; 5.45] | – |
| S1 | E2 | fp16 (variant) | query_cosine_python | 1.0000 / 1.0000 / mean 1.0000 [n=30; 6.43 ⚑] | – | 1.0000 / 1.0000 / mean 1.0000 [n=30; 5.45] | – |
| S1 | E2 | fp16 (variant) | query_cosine_python_pinned | 0.9976 / 0.9981 / mean 0.9974 [n=30; 6.43 ⚑] | – | 0.9976 / 0.9981 / mean 0.9974 [n=30; 5.45] | – |
| S1 | E2 | fp16 (variant) | retrieval_fusion_ms | 1.6 / 4.2 [n=30; 6.43 ⚑] | – | 1.5 / 2.3 [n=30; 5.33] | – |
| S1 | E2 | fp16 (variant) | chunk_embed_ms | 16.0 / 17.6 [n=200; 6.43 ⚑] | – | 16.1 / 17.5 [n=200; 5.45] | – |
| S1 | E2 | fp16 (variant) | load_ms | 5,390 [n=1; 6.43 ⚑] | – | 995 [n=1; 5.45] | – |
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

| Model | Cold download | Cold load | Warm load | Prompt tokens (max) | Output tokens (max) | First token p50 / p95 | Total p50 / p95 | Schema-valid | Stopped at 400 | load1 flagged | Claims | Quotes exact in cited chunk / in any of the 6 / loose |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| llm_small (Llama-3.2-1B-Instruct-q4f16_1-MLC) | 704.4 MB | 78.2 s | 1.9 s | 2318 | 400 | 5.19 / 5.50 s | 13.33 / 13.82 s | 3/10 | 7 | 0 | 3 | 0 / 0 / 0 |
| llm_main (Qwen3-1.7B-q4f16_1-MLC) | 986.6 MB | 93.3 s | 2.2 s | 2415 | 396 | 8.28 / 8.52 s | 19.52 / 24.88 s | 9/10 | 1 | 0 | 21 | 7 / 13 / 16 |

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

| Runtime, data and page JS (gzip -9) | Bytes |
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

Per-visit automatic download for evidence mode, as decided (models, the ORT runtime, the data and index files and the page JS; the answer page's JS is loaded only after the consent click; cap 100 MB = 100,000,000 bytes):

| Backend | Model files | Runtime | Data | Page JS | Total | Under cap |
|---|---|---|---|---|---|---|
| webgpu | embedder_alt@q8 23,686,811 + reranker@fp16 46,322,775 | 6,616,071 | 2,108,432 | 161,524 | 78,895,613 (78.9 MB) | yes |
| wasm | embedder_alt@q8 23,686,811 + reranker@q8 23,856,961 | 6,616,071 | 2,108,432 | 161,524 | 56,429,799 (56.4 MB) | yes |

### Decision per gate

#### isolation: on

| Option | Backend | Pass | Checks |
|---|---|---|---|
| COOP+COEP | wasm | yes | ✓ cross-encoder R30 p50 7819 ms plain -> 2169 ms isolated (+72.3% faster; needs >= 20%)<br>✓ wasm-iso (invocation 20261221T230743Z-f644) loaded every retrieval model from the network under COOP + COEP, with no CSP violation; llm_main, llm_small downloaded under isolation too |

#### S1: embedder_alt

| Option | Backend | Pass | Checks |
|---|---|---|---|
| E1 | webgpu | no | ✓ [q8] chunk cosine vs Python mean 0.9986 (>= 0.99; n=200)<br>✗ query embed p50 66.1 ms (<= 50)<br>✓ retrieval + fusion p50 1.9 ms (<= 150)<br>✓ download embedder@q8 34.7 MB + reranker@fp16 46.3 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 89.9 MB (<= 100.0 MB) |
| E1 | wasm | yes | ✓ [q8] chunk cosine vs Python mean 0.9989 (>= 0.99; n=200)<br>✓ query embed p50 12.4 ms (<= 150)<br>✓ retrieval + fusion p50 1.8 ms (<= 300)<br>✓ download embedder@q8 34.7 MB + reranker@q8 23.9 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 67.5 MB (<= 100.0 MB) |
| E2 | webgpu | yes | ✓ [q8] chunk cosine vs Python mean 0.9995 (>= 0.99; n=200)<br>✓ query embed p50 26.9 ms (<= 50)<br>✓ retrieval + fusion p50 1.9 ms (<= 150)<br>✓ download embedder_alt@q8 23.7 MB + reranker@fp16 46.3 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 78.9 MB (<= 100.0 MB) |
| E2 | wasm | yes | ✓ [q8] chunk cosine vs Python mean 0.9997 (>= 0.99; n=200)<br>✓ query embed p50 4.3 ms (<= 150)<br>✓ retrieval + fusion p50 1.8 ms (<= 300)<br>✓ download embedder_alt@q8 23.7 MB + reranker@q8 23.9 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 56.4 MB (<= 100.0 MB) |

#### S2: depth 30

| Option | Backend | Pass | Checks |
|---|---|---|---|
| R30 | webgpu | yes | ✓ [fp16] 30 pairs p50 303 ms (<= 1000)<br>✓ top-8 overlap with Python p50 1.000 (mean 1.000; >= 0.9) |
| R30 | wasm | yes | ✓ [q8] 30 pairs p50 2169 ms (<= 4000)<br>✓ top-8 overlap with Python p50 1.000 (mean 0.975; >= 0.9) |

#### S3: offline
LI0: measured offline only; the app never names it.

| Option | Backend | Pass | Checks |
|---|---|---|---|
| LI1 | webgpu | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ 1-bit file 0.85 MB gzip (<= 4 MB)<br>✗ 1-bit vs fp32 top-10 overlap p50 0.500 (mean 0.457; >= 0.8)<br>✓ encode + MaxSim over 50 p50 36.9 ms (<= 150)<br>✗ download embedder_alt@q8 23.7 MB + reranker@fp16 46.3 MB + colbert@int8 20.8 MB + runtime 6.6 MB + data 3.0 MB + page JS 0.2 MB = 100.6 MB (<= 100.0 MB) |
| LI1 | wasm | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ 1-bit file 0.85 MB gzip (<= 4 MB)<br>✗ 1-bit vs fp32 top-10 overlap p50 0.500 (mean 0.457; >= 0.8)<br>✓ encode + MaxSim over 50 p50 3.9 ms (<= 500)<br>✓ download embedder_alt@q8 23.7 MB + reranker@q8 23.9 MB + colbert@int8 20.8 MB + runtime 6.6 MB + data 3.0 MB + page JS 0.2 MB = 78.1 MB (<= 100.0 MB) |
| LI2 | webgpu | no | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✗ encode 30 + MaxSim p50 1230 ms (<= 500)<br>✓ download embedder_alt@q8 23.7 MB + reranker@fp16 46.3 MB + colbert@int8 20.8 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 99.7 MB (<= 100.0 MB) |
| LI2 | wasm | yes | ✓ [int8] runs in Transformers.js; query-token cosine vs PyLate mean 0.9938 (>= 0.98)<br>✓ encode 30 + MaxSim p50 1059 ms (<= 2000)<br>✓ download embedder_alt@q8 23.7 MB + reranker@q8 23.9 MB + colbert@int8 20.8 MB + runtime 6.6 MB + data 2.1 MB + page JS 0.2 MB = 77.3 MB (<= 100.0 MB) |

#### S4: W0 (no on-device answers)

| Option | Backend | Pass | Checks |
|---|---|---|---|
| W1 | webgpu | no | ✓ llm_main cached: warm load 2.2 s<br>✓ 6-chunk prompt max 2415 tokens (<= 3696)<br>✓ output max 396 tokens (<= 400)<br>✗ first token p50 8.28 s (<= 3 s)<br>✗ total p50 19.52 s (<= 15 s)<br>✓ schema-valid JSON 9/10 (>= 8) |
| W2 | webgpu | no | ✓ llm_small cached: warm load 1.9 s<br>✓ 6-chunk prompt max 2318 tokens (<= 3696)<br>✓ output max 400 tokens (<= 400)<br>✗ first token p50 5.19 s (<= 3 s)<br>✓ total p50 13.33 s (<= 15 s)<br>✗ schema-valid JSON 3/10 (>= 8) |


### Hosts

CSP `connect-src` sources, from the CSP the spike ran under (no violations), for each host family contacted. The loader must check every file's sha256 from models.lock.json.

- Evidence mode: `https://huggingface.co`, `https://*.huggingface.co`, `https://*.hf.co`
- Answer-model downloads (recorded; not used, no answer model is offered): `https://huggingface.co`, `https://*.huggingface.co`, `https://*.hf.co`, `https://raw.githubusercontent.com`

<!-- end generated -->
