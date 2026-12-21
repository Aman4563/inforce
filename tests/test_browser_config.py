"""G1 decision table (inforce.browser_config.decide), driven by results dicts.

The fixture mirrors the shape spike/run.spec.ts and spike/answer.spec.ts write: one session per
(backend, isolated), rows tagged with the session's invocation_id, the WebGPU file rows marked
`variant: true` with the per-backend dtype, `backend_files`, `cross_dtype`, `model_bytes`, `sizes`,
`hosts` and an `answers` section. Every base value passes; each test moves one value to an edge.
"""

import copy
import json

import pytest

from inforce import browser_config as bc
from inforce.browser_config import MeasurementError, SpikeNoGo, decide

MB = 1_000_000
SESSIONS = [("webgpu", False), ("wasm", False), ("webgpu", True), ("wasm", True)]
ROLE_OF = {
    "E1": "embedder",
    "E2": "embedder_alt",
    "R30": "reranker",
    "R20": "reranker",
    "model": None,
    "LI1": "colbert",
    "LI2": "colbert",
}
BACKEND_FILES = {
    "embedder": {"wasm": "q8", "webgpu": "fp16", "webgpu_requires": ["shader-f16"]},
    "embedder_alt": {"wasm": "q8", "webgpu": "fp16", "webgpu_requires": ["shader-f16"]},
    "reranker": {"wasm": "q8", "webgpu": "fp16", "webgpu_requires": ["shader-f16"]},
    "colbert": {"wasm": "int8", "webgpu": "int8", "webgpu_requires": []},
}
# Small enough that embedder + reranker + ColBERT + the 1-bit file fit under 100 MB everywhere.
SMALL_BYTES = {
    "embedder@q8": 20 * MB,
    "embedder@fp16": 30 * MB,
    "embedder_alt@q8": 15 * MB,
    "embedder_alt@fp16": 25 * MB,
    "reranker@q8": 15 * MB,
    "reranker@fp16": 25 * MB,
    "colbert@int8": 20 * MB,
    "colbert@fp32": 70 * MB,
}
# model_bytes measured by the spike (docs/decisions/0001-browser-spike.json, Task 2).
MEASURED_BYTES = {
    "embedder@q8": 34_726_871,
    "embedder@fp16": 67_461_657,
    "embedder_alt@q8": 23_686_811,
    "embedder_alt@fp16": 46_011_705,
    "reranker@q8": 23_856_961,
    "reranker@fp16": 46_322_775,
    "colbert@int8": 20_834_421,
    "colbert@fp32": 71_576_630,
}


def _sid(backend, isolated):
    return f"inv-{backend}{'-iso' if isolated else ''}"


def _row(
    gate,
    option,
    metric,
    backend,
    isolated,
    p50,
    *,
    mean=None,
    n=30,
    dtype=None,
    variant=False,
    unit="ms",
):
    return {
        "gate": gate,
        "option": option,
        "metric": metric,
        "backend": backend,
        "isolated": isolated,
        "p50": p50,
        "p95": p50,
        "mean": p50 if mean is None else mean,
        "n": n,
        "unit": unit,
        "dtype": dtype,
        "variant": variant,
        "invocation_id": _sid(backend, isolated),
        "load1": 1.5,
        "load_flag": False,
    }


def _rows_for(backend, isolated):
    rows = []
    gpu = backend == "webgpu"
    for option, role in (("E1", "embedder"), ("E2", "embedder_alt")):
        files = [("q8", False)] + ([("fp16", True)] if gpu else [])
        for dtype, variant in files:
            slow = gpu and dtype == "q8"  # pinned q8 on WebGPU misses, as measured
            kw = {"dtype": dtype, "variant": variant}
            rows += [
                _row("S1", option, "load_ms", backend, isolated, 3000, n=1, **kw),
                _row("S1", option, "query_embed_ms", backend, isolated, 85 if slow else 20, **kw),
                _row(
                    "S1",
                    option,
                    "chunk_cosine_python",
                    backend,
                    isolated,
                    0.999,
                    mean=0.999,
                    n=200,
                    unit="cosine",
                    **kw,
                ),
                _row("S1", option, "retrieval_fusion_ms", backend, isolated, 2.0, **kw),
            ]
    rows.append(
        _row("S1", "bm25", "bm25_top30_match_python", backend, isolated, 1.0, unit="fraction")
    )
    files = [("q8", False)] + ([("fp16", True)] if gpu else [])
    for dtype, variant in files:
        slow = gpu and dtype == "q8"
        kw = {"dtype": dtype, "variant": variant}
        wasm_r30 = 3000 if isolated else 8000
        wasm_r20 = 1600 if isolated else 5000
        rows += [
            _row("S2", "model", "load_ms", backend, isolated, 3000, n=1, **kw),
            _row(
                "S2",
                "R30",
                "pairs_ms",
                backend,
                isolated,
                (8700 if slow else 300) if gpu else wasm_r30,
                **kw,
            ),
            _row(
                "S2",
                "R30",
                "top8_overlap_python",
                backend,
                isolated,
                1.0,
                mean=0.975,
                unit="fraction",
                **kw,
            ),
            _row(
                "S2",
                "R20",
                "pairs_ms",
                backend,
                isolated,
                (4700 if slow else 200) if gpu else wasm_r20,
                **kw,
            ),
            _row(
                "S2",
                "R20",
                "top8_overlap_python",
                backend,
                isolated,
                1.0,
                mean=0.98,
                unit="fraction",
                **kw,
            ),
        ]
    files = [("int8", False)] + ([("fp32", True)] if gpu else [])
    for dtype, variant in files:
        kw = {"dtype": dtype, "variant": variant}
        rows += [
            _row("S3", "model", "load_ms", backend, isolated, 3000, n=1, **kw),
            _row(
                "S3",
                "model",
                "query_token_cosine_pylate",
                backend,
                isolated,
                0.995,
                mean=0.994,
                n=320,
                unit="cosine",
                **kw,
            ),
            _row("S3", "LI1", "encode_maxsim50_ms", backend, isolated, 40 if gpu else 6, **kw),
            _row(
                "S3",
                "LI1",
                "top10_overlap_1bit_vs_fp32",
                backend,
                isolated,
                0.9,
                mean=0.88,
                unit="fraction",
                **kw,
            ),
            _row(
                "S3",
                "LI2",
                "encode30_maxsim_ms",
                backend,
                isolated,
                (350 if dtype == "fp32" else 400) if gpu else 1500,
                **kw,
            ),
        ]
    return rows


def _answers_model(
    model_id,
    first_token_ms=1500,
    total_ms=8000,
    schema_valid=10,
    prompt_tokens=2500,
    completion_tokens=200,
    ok=True,
):
    qs = []
    for i in range(10):
        qs.append(
            {
                "id": f"q{i:02d}",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "first_token_ms": first_token_ms,
                "total_ms": total_ms,
                "finish_reason": "stop",
                "json_valid": i < schema_valid,
                "schema_valid": i < schema_valid,
                "load1": 1.0,
                "load_flag": False,
            }
        )
    cold = {
        "ok": ok,
        "isolated": True,
        "ms": 60000,
        "bytes": 700 * MB,
        "hosts": ["huggingface.co", "raw.githubusercontent.com", "cas-bridge.xethub.hf.co"],
        "error": None if ok else "TypeError: Failed to fetch",
        "error_kind": None if ok else "network",
    }
    return {
        "model_id": model_id,
        "cold": cold,
        "warm": {"ok": ok, "ms": 4000, "error": None},
        "questions": qs if ok else [],
    }


def make_results():
    sessions, rows = [], []
    for backend, isolated in SESSIONS:
        sessions.append(
            {
                "backend": backend,
                "isolated": isolated,
                "invocation_id": _sid(backend, isolated),
                "load1_basis": "block_start",
                "model_source": "network" if isolated else "disk",
                "gates": ["S1", "S2", "S3"],
                "cross_origin_isolated": isolated,
                "load_max": 4,
            }
        )
        rows += _rows_for(backend, isolated)
    return {
        "sessions": sessions,
        "runs": rows,
        "errors": [],
        "sizes": {"colbert_1bit.bin": 848_970},
        "backend_files": copy.deepcopy(BACKEND_FILES),
        "cross_dtype": {
            "embedder": {"chunk_cosine": {"mean": 0.9974, "min": 0.9949, "n": 200}},
            "embedder_alt": {"chunk_cosine": {"mean": 0.9983, "min": 0.9973, "n": 200}},
        },
        "model_bytes": dict(SMALL_BYTES),
        "hosts": ["huggingface.co", "us.aws.cdn.hf.co"],
        "answers": {
            "backend": "webgpu",
            "models": {
                "llm_main": _answers_model("Qwen3-1.7B-q4f16_1-MLC"),
                "llm_small": _answers_model("Llama-3.2-1B-Instruct-q4f16_1-MLC"),
            },
        },
    }


def setv(results, gate, option, metric, backend, *, isolated=None, dtype=None, **fields):
    """Set fields on matching rows (isolated None = both; dtype None = the backend's file)."""
    hit = 0
    for r in results["runs"]:
        if (r["gate"], r["option"], r["metric"], r["backend"]) != (gate, option, metric, backend):
            continue
        if isolated is not None and r["isolated"] != isolated:
            continue
        role = ROLE_OF.get(option) or {"S2": "reranker", "S3": "colbert"}.get(gate)
        want = dtype or (BACKEND_FILES[role][backend] if role else None)
        if want is not None and r["dtype"] != want:
            continue
        r.update(fields)
        hit += 1
    assert hit, (gate, option, metric, backend, isolated, dtype)


def cfg(results):
    return decide(results).to_dict()


# --- the brief's table ------------------------------------------------------------------------


def test_everything_passes():
    c = cfg(make_results())
    assert c["embedder"] == {"role": "embedder"}
    assert c["reranker"] == {"depth": 30, "progressive": False}
    assert c["late_interaction"] == "browser-1bit"
    assert c["llm"] == {"offer": ["llm_main", "llm_small"], "default": "llm_main"}
    assert c["isolation"] is True
    assert c["provisional"] is False and c["provisional_reason"] is None


def test_li1_file_over_4mb_and_li2_passing_is_onthefly():
    r = make_results()
    r["sizes"]["colbert_1bit.bin"] = 4_500_000
    assert cfg(r)["late_interaction"] == "browser-onthefly"


def test_li1_file_at_exactly_4mb_passes():
    r = make_results()
    r["sizes"]["colbert_1bit.bin"] = 4_000_000
    assert cfg(r)["late_interaction"] == "browser-1bit"


def test_late_interaction_passing_on_webgpu_only_is_offline():
    r = make_results()
    setv(r, "S3", "LI1", "encode_maxsim50_ms", "wasm", p50=600)  # WASM budget 500 ms
    setv(r, "S3", "LI2", "encode30_maxsim_ms", "wasm", p50=2500)  # WASM budget 2 s
    assert cfg(r)["late_interaction"] == "offline"


# S2 changes go to the isolated sessions (the production configuration); plain WASM stays at
# 8 s / 5 s, so isolation stays on and the isolated rows decide.


def test_reranker_wasm_30_pairs_4_6s_and_20_pairs_3_1s():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=4600)
    setv(r, "S2", "R20", "pairs_ms", "wasm", isolated=True, p50=3100)
    c = cfg(r)
    assert c["isolation"] is True
    assert c["reranker"] == {"depth": 20, "progressive": False}


def test_reranker_20_pairs_at_4_4s_is_progressive():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=6000)
    setv(r, "S2", "R20", "pairs_ms", "wasm", isolated=True, p50=4400)
    c = cfg(r)
    assert c["isolation"] is True
    assert c["reranker"] == {"depth": 20, "progressive": True}


def test_reranker_budget_edges():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=4000)  # exactly the budget
    setv(r, "S2", "R30", "pairs_ms", "webgpu", p50=1000)
    assert cfg(r)["reranker"] == {"depth": 30, "progressive": False}
    setv(r, "S2", "R30", "top8_overlap_python", "webgpu", p50=0.875)  # overlap under 0.9
    assert cfg(r)["reranker"] == {"depth": 20, "progressive": False}


def test_qwen_first_token_3_4s_with_llama_passing():
    r = make_results()
    r["answers"]["models"]["llm_main"] = _answers_model(
        "Qwen3-1.7B-q4f16_1-MLC", first_token_ms=3400
    )
    assert cfg(r)["llm"] == {"offer": ["llm_small"], "default": "llm_small"}


def test_both_llms_fail():
    r = make_results()
    r["answers"]["models"]["llm_main"] = _answers_model("Qwen3-1.7B-q4f16_1-MLC", ok=False)
    r["answers"]["models"]["llm_small"] = _answers_model(
        "Llama-3.2-1B-Instruct-q4f16_1-MLC", total_ms=15_500
    )
    c = cfg(r)
    assert c["llm"] == {"offer": [], "default": None}
    # Ruling 6: the hosts the LLM loads contacted are recorded even when nothing is offered.
    assert c["allowed_hosts"]["llm"] == [
        "cas-bridge.xethub.hf.co",
        "huggingface.co",
        "raw.githubusercontent.com",
    ]


@pytest.mark.parametrize(
    ("change", "passes"),
    [
        ({"first_token_ms": 3000}, True),
        ({"total_ms": 15_000}, True),
        ({"schema_valid": 8}, True),
        ({"schema_valid": 7}, False),
        ({"prompt_tokens": 3696}, True),
        ({"prompt_tokens": 3697}, False),
        ({"completion_tokens": 401}, False),
    ],
)
def test_llm_edges(change, passes):
    r = make_results()
    r["answers"]["models"]["llm_main"] = _answers_model("Qwen3-1.7B-q4f16_1-MLC", **change)
    offer = cfg(r)["llm"]["offer"]
    assert ("llm_main" in offer) is passes


def test_isolation_25_percent_with_hosts_loading():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=False, p50=4000)
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=3000)
    assert cfg(r)["isolation"] is True


def test_isolation_15_percent_is_off():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=False, p50=3530)
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=3000)
    assert cfg(r)["isolation"] is False


def test_isolation_exactly_20_percent_passes():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=False, p50=3750)
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=3000)
    assert cfg(r)["isolation"] is True


def test_isolation_off_without_network_evidence_under_isolation():
    r = make_results()
    for s in r["sessions"]:
        s["model_source"] = "disk"
    assert cfg(r)["isolation"] is False


def test_isolation_off_when_an_isolated_model_load_errors():
    r = make_results()
    r["errors"].append(
        {
            "gate": "S2",
            "option": "model",
            "dtype": "q8",
            "variant": False,
            "backend": "wasm",
            "isolated": True,
            "invocation_id": "inv-wasm-iso",
            "error": "TypeError: Failed to fetch",
        }
    )
    r["runs"] = [
        x
        for x in r["runs"]
        if not (
            x["gate"] == "S2" and x["backend"] == "wasm" and x["isolated"] and x["dtype"] == "q8"
        )
    ]
    assert cfg(r)["isolation"] is False


def test_isolation_off_when_an_llm_cannot_reach_its_hosts_under_isolation():
    r = make_results()
    r["answers"]["models"]["llm_small"] = _answers_model(
        "Llama-3.2-1B-Instruct-q4f16_1-MLC", ok=False
    )
    assert cfg(r)["isolation"] is False


def test_embedder_cosine_0_985_falls_back():
    r = make_results()
    setv(r, "S1", "E1", "chunk_cosine_python", "wasm", mean=0.985, p50=0.985)
    assert cfg(r)["embedder"] == {"role": "embedder_alt"}


def test_embedder_query_budget_edges():
    r = make_results()
    setv(r, "S1", "E1", "query_embed_ms", "webgpu", p50=50)
    setv(r, "S1", "E1", "query_embed_ms", "wasm", p50=150)
    assert cfg(r)["embedder"] == {"role": "embedder"}
    setv(r, "S1", "E1", "query_embed_ms", "webgpu", p50=50.1)
    assert cfg(r)["embedder"] == {"role": "embedder_alt"}


def test_both_embedders_failing_is_no_go():
    r = make_results()
    setv(r, "S1", "E1", "chunk_cosine_python", "wasm", mean=0.985)
    setv(r, "S1", "E2", "retrieval_fusion_ms", "webgpu", p50=151)
    with pytest.raises(SpikeNoGo):
        decide(r)


# --- controller rulings -----------------------------------------------------------------------


def test_cap_e1_fp16_plus_reranker_fp16_is_over_100mb():
    """Ruling 2: 67.46 + 46.32 = 113.8 MB on WebGPU, so E1 cannot fit and E2 follows."""
    r = make_results()
    r["model_bytes"] = dict(MEASURED_BYTES)
    c = cfg(r)
    assert c["embedder"] == {"role": "embedder_alt"}
    # E2 fp16 + reranker fp16 = 92.3 MB; adding ColBERT int8 (20.8 MB) breaks the cap.
    assert c["late_interaction"] == "offline"


def test_cap_exactly_100mb_passes():
    r = make_results()
    r["model_bytes"]["embedder@fp16"] = 100 * MB - r["model_bytes"]["reranker@fp16"]
    assert cfg(r)["embedder"] == {"role": "embedder"}
    r["model_bytes"]["embedder@fp16"] += 1
    assert cfg(r)["embedder"] == {"role": "embedder_alt"}


def test_webgpu_uses_the_per_backend_file_for_embedder_and_reranker():
    """Ruling 1: the fp16 rows decide WebGPU for these roles; the slow q8 rows do not."""
    c = cfg(make_results())  # q8 WebGPU rows miss (85 ms, 8.7 s); fp16 rows pass
    assert c["embedder"] == {"role": "embedder"} and c["reranker"]["depth"] == 30


def test_webgpu_ignores_pinned_rows_when_a_per_backend_file_exists():
    r = make_results()
    setv(r, "S1", "E1", "query_embed_ms", "webgpu", p50=60)  # the fp16 row misses
    setv(r, "S1", "E1", "query_embed_ms", "webgpu", dtype="q8", p50=40)  # the q8 row passes
    assert cfg(r)["embedder"] == {"role": "embedder_alt"}


def test_colbert_variant_rows_never_count():
    """Ruling 1: no per-backend ColBERT file, so the fast fp32 variant cannot rescue LI2."""
    r = make_results()
    r["sizes"]["colbert_1bit.bin"] = 4_500_000  # LI1 out
    setv(r, "S3", "LI2", "encode30_maxsim_ms", "webgpu", p50=3181)  # int8 misses 500 ms
    assert cfg(r)["late_interaction"] == "offline"


def test_cross_dtype_cosine_under_099_fails_the_per_backend_embedder():
    r = make_results()
    r["cross_dtype"]["embedder"]["chunk_cosine"]["mean"] = 0.989
    assert cfg(r)["embedder"] == {"role": "embedder_alt"}


def test_cross_dtype_cosine_missing_is_a_measurement_error():
    r = make_results()
    del r["cross_dtype"]["embedder"]
    with pytest.raises(MeasurementError, match="cross_dtype"):
        decide(r)


def test_mixed_load_bases_are_refused():
    """Ruling 4: never mix block_end legacy rows with block_start ones in one decision."""
    r = make_results()
    for s in r["sessions"]:
        if s["backend"] == "webgpu" and s["isolated"]:
            s["load1_basis"] = "block_end"
    with pytest.raises(MeasurementError, match="load1_basis"):
        decide(r)


def test_legacy_sessions_decide_together():
    r = make_results()
    for s in r["sessions"]:
        s["load1_basis"] = "block_end"
    assert cfg(r)["late_interaction"] == "browser-1bit"


def test_rows_from_other_invocations_are_ignored():
    r = make_results()
    stale = copy.deepcopy(
        [
            x
            for x in r["runs"]
            if x["metric"] == "query_embed_ms" and x["option"] == "E1" and x["backend"] == "wasm"
        ]
    )
    for x in stale:
        x.update(invocation_id="old", p50=999)
    r["runs"] += stale
    assert cfg(r)["embedder"] == {"role": "embedder"}


def test_cosine_rows_need_not_have_30_runs():
    r = make_results()
    setv(r, "S1", "E1", "chunk_cosine_python", "wasm", n=200)
    setv(r, "S3", "model", "query_token_cosine_pylate", "wasm", n=320)
    assert cfg(r)["embedder"] == {"role": "embedder"}


def test_timing_rows_with_too_few_runs_are_refused():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, n=5)
    with pytest.raises(MeasurementError, match="n=5"):
        decide(r)


def test_a_missing_row_without_an_error_is_refused():
    r = make_results()
    r["runs"] = [
        x
        for x in r["runs"]
        if x["metric"] != "retrieval_fusion_ms"
        or x["backend"] != "wasm"
        or not x["isolated"]
        or x["option"] != "E1"
    ]
    with pytest.raises(MeasurementError, match="retrieval_fusion_ms"):
        decide(r)


def test_flagged_rows_make_the_decision_provisional():
    """Controller amendment: flagged rows are kept and the decision is marked provisional."""
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, load1=5.3, load_flag=True)
    c = cfg(r)
    assert c["reranker"] == {"depth": 30, "progressive": False}
    assert c["provisional"] is True
    assert "S2 R30 pairs_ms wasm-iso" in c["provisional_reason"]
    assert "5.3" in c["provisional_reason"]


def test_flagged_rows_outside_the_decision_do_not_count():
    r = make_results()
    setv(r, "S1", "bm25", "bm25_top30_match_python", "wasm", isolated=True, load_flag=True)
    assert cfg(r)["provisional"] is False


def test_flagged_llm_questions_make_the_decision_provisional():
    r = make_results()
    r["answers"]["models"]["llm_small"]["questions"][3]["load_flag"] = True
    assert cfg(r)["provisional"] is True


def test_llm_needs_ten_questions():
    r = make_results()
    r["answers"]["models"]["llm_main"]["questions"].pop()
    with pytest.raises(MeasurementError, match="10 questions"):
        decide(r)


def test_allowed_hosts():
    c = cfg(make_results())
    assert c["allowed_hosts"] == {
        "evidence": ["huggingface.co", "us.aws.cdn.hf.co"],
        "llm": ["cas-bridge.xethub.hf.co", "huggingface.co", "raw.githubusercontent.com"],
    }


def test_output_shape_and_load_round_trip(tmp_path):
    c = decide(make_results())
    d = c.to_dict()
    assert list(d) == [
        "embedder",
        "reranker",
        "late_interaction",
        "llm",
        "isolation",
        "allowed_hosts",
        "provisional",
        "provisional_reason",
    ]
    p = tmp_path / "browser.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    assert bc.load(p).to_dict() == d


def test_load_rejects_unknown_values(tmp_path):
    d = decide(make_results()).to_dict()
    d["late_interaction"] = "browser-2bit"
    p = tmp_path / "browser.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError):
        bc.load(p)


def test_cli_writes_config(tmp_path, capsys):
    res = tmp_path / "results.json"
    res.write_text(json.dumps(make_results()), encoding="utf-8")
    out = tmp_path / "browser.json"
    bc.main(["--results", str(res), "--write", str(out)])
    assert json.loads(out.read_text(encoding="utf-8")) == decide(make_results()).to_dict()
    assert "S1" in capsys.readouterr().out


def test_decide_is_pure():
    r = make_results()
    before = copy.deepcopy(r)
    decide(r)
    assert r == before
