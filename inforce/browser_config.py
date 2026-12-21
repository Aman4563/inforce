"""Gate G1 (M1 browser spike): turn the spike's measured results into config/browser.json.

`decide(results)` is pure: it reads only the results dict that web/spike/run.spec.ts and
web/spike/answer.spec.ts write (docs/decisions/0001-browser-spike.json) and applies the G1 table
with the controller's rulings:

- R11: S1-S3 and isolation must pass on both backends (WebGPU and WASM); S4 is WebGPU only (M4).
- p50 decides timings and overlaps; G1 names the mean for cosines.
- Isolation is decided first, because it applies site-wide; S1-S3 are then judged on the sessions
  served that way (isolated sessions if isolation passes, plain ones if not).
- Ruling 1: on WebGPU the embedder and reranker roles are judged on their per-backend file
  (`backend_files`, from models.lock.json `webgpu`); every other row must be the pinned file
  (`variant` false). The ColBERT role has no per-backend file. A per-backend embedder file must
  agree with the pinned one (Python chunk cosine >= 0.99, `cross_dtype`), since the offline index
  is built from the pinned file.
- Ruling 2: the automatic download for evidence mode (embedder + reranker + late-interaction files,
  per backend, `model_bytes`) must stay at or under 100 MB (1e6 bytes each); options are tried in
  table order and one that pushes the total over fails. The opt-in LLMs are outside the cap.
- Ruling 4: only rows of the session of record (same invocation_id) count; sessions judged together
  must share one load1_basis; cosine rows are not assumed to have 30 runs.
- Controller amendment (load): rows measured at load1 >= the session's threshold (`load_flag`) are
  kept, and the decision is marked provisional with the reason.
- allowed_hosts: `evidence` is every model host the retrieval sessions contacted; `llm` is every
  host the on-device answer models' downloads contacted (ruling 6), recorded even under W0, when
  no answer model is offered and those hosts are not needed.

Data that cannot support a decision (a missing row with no recorded error, too few runs, mixed
load bases) raises MeasurementError rather than falling back silently. S1 with every option
failing raises SpikeNoGo ("stop and ask the owner").

CLI: python -m inforce.browser_config --results <json> --write config/browser.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "browser.json"

BACKENDS = ("webgpu", "wasm")
CAP_BYTES = 100_000_000  # ruling 2: 100 MB per visit, automatic, evidence mode
WEBGPU_FILE_ROLES = {"embedder", "embedder_alt", "reranker"}  # ruling 1

# S1 embedder
EMBEDDERS = (("E1", "embedder"), ("E2", "embedder_alt"))
COSINE_MIN = 0.99
QUERY_EMBED_MS = {"webgpu": 50, "wasm": 150}
FUSION_MS = {"webgpu": 150, "wasm": 300}
CROSS_DTYPE_MIN = 0.99
# S2 reranker
PAIRS_MS = {"webgpu": 1000, "wasm": 4000}
RERANK_OVERLAP_MIN = 0.9
# S3 late interaction
TOKEN_COSINE_MIN = 0.98
LI1_FILE = "colbert_1bit.bin"
LI1_FILE_MAX = 4_000_000  # gzip bytes
LI1_OVERLAP_MIN = 0.8
LI1_MS = {"webgpu": 150, "wasm": 500}
LI2_MS = {"webgpu": 500, "wasm": 2000}
LATE_INTERACTION = ("browser-1bit", "browser-onthefly", "offline")
# S4 on-device answers (WebGPU only)
LLMS = (("W1", "llm_main"), ("W2", "llm_small"))
QUESTIONS = 10
PROMPT_TOKENS_MAX = 3696
OUTPUT_TOKENS_MAX = 400
FIRST_TOKEN_MS = 3000
TOTAL_MS = 15000
SCHEMA_VALID_MIN = 8
# Isolation
ISOLATION_GAIN_MIN = 0.20

# Least runs a deciding row needs (G1: one warm-up plus 30 runs; 200 chunks for the chunk cosine;
# query-token cosines count tokens, so they only need the 30 queries' worth).
MIN_N = {
    "query_embed_ms": 30,
    "retrieval_fusion_ms": 30,
    "chunk_cosine_python": 200,
    "pairs_ms": 30,
    "top8_overlap_python": 30,
    "query_token_cosine_pylate": 30,
    "encode_maxsim50_ms": 30,
    "top10_overlap_1bit_vs_fp32": 30,
    "encode30_maxsim_ms": 30,
    "load_ms": 1,
}


class SpikeNoGo(Exception):
    """No embedder passes S1: there is no viable demo. Stop and ask the owner."""


class MeasurementError(ValueError):
    """The results cannot support a decision (missing, too few or mixed measurements)."""


@dataclass(frozen=True)
class BrowserConfig:
    embedder_role: str
    reranker_depth: int
    reranker_progressive: bool
    late_interaction: str
    llm_offer: tuple[str, ...]
    llm_default: str | None
    isolation: bool
    evidence_hosts: tuple[str, ...]
    llm_hosts: tuple[str, ...]
    provisional: bool = False
    provisional_reason: str | None = None
    # Per-gate, per-option, per-backend outcomes with their measured reasons (not written out).
    gates: tuple[dict, ...] = field(default=(), compare=False, repr=False)

    def to_dict(self) -> dict:
        return {
            "embedder": {"role": self.embedder_role},
            "reranker": {"depth": self.reranker_depth, "progressive": self.reranker_progressive},
            "late_interaction": self.late_interaction,
            "llm": {"offer": list(self.llm_offer), "default": self.llm_default},
            "isolation": self.isolation,
            "allowed_hosts": {"evidence": list(self.evidence_hosts), "llm": list(self.llm_hosts)},
            "provisional": self.provisional,
            "provisional_reason": self.provisional_reason,
        }

    @classmethod
    def from_dict(cls, d: dict) -> BrowserConfig:
        role = d["embedder"]["role"]
        depth = d["reranker"]["depth"]
        progressive = d["reranker"]["progressive"]
        li = d["late_interaction"]
        offer = tuple(d["llm"]["offer"])
        default = d["llm"]["default"]
        llm_roles = {r for _, r in LLMS}
        ok = (
            role in {r for _, r in EMBEDDERS}
            and depth in (30, 20)
            and isinstance(progressive, bool)
            and li in LATE_INTERACTION
            and set(offer) <= llm_roles
            and (default in offer if default is not None else not offer)
            and isinstance(d["isolation"], bool)
            and isinstance(d["provisional"], bool)
            and (d["provisional_reason"] is None) == (not d["provisional"])
        )
        if not ok:
            raise ValueError(f"not a valid browser config: {d}")
        return cls(
            embedder_role=role,
            reranker_depth=depth,
            reranker_progressive=progressive,
            late_interaction=li,
            llm_offer=offer,
            llm_default=default,
            isolation=d["isolation"],
            evidence_hosts=tuple(d["allowed_hosts"]["evidence"]),
            llm_hosts=tuple(d["allowed_hosts"]["llm"]),
            provisional=d["provisional"],
            provisional_reason=d["provisional_reason"],
        )


def load(path: str | Path = CONFIG_PATH) -> BrowserConfig:
    return BrowserConfig.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


# --- reading the results --------------------------------------------------------------------


def _name(backend: str, isolated: bool) -> str:
    return f"{backend}{'-iso' if isolated else ''}"


class _Results:
    """Row lookup over one results dict, recording which rows a decision used."""

    def __init__(self, results: dict):
        self.r = results
        self.used: list[dict] = []
        self.backend_files = results.get("backend_files")
        if not self.backend_files:
            raise MeasurementError("results lack backend_files; re-run web/spike/run.spec.ts")

    def session(self, backend: str, isolated: bool) -> dict:
        hits = [
            s
            for s in self.r.get("sessions", [])
            if s["backend"] == backend and s["isolated"] == isolated
        ]
        if len(hits) != 1:
            raise MeasurementError(f"{len(hits)} sessions for {_name(backend, isolated)}")
        return hits[0]

    def file_dtype(self, role: str, backend: str) -> str:
        return self.backend_files[role][backend]

    def per_backend(self, role: str, backend: str) -> bool:
        files = self.backend_files[role]
        return backend == "webgpu" and files["webgpu"] != files["wasm"]

    def _accepts(self, row: dict, role: str | None, backend: str) -> bool:
        if role is None:  # bm25: no model file
            return not row.get("variant")
        if row.get("dtype") != self.file_dtype(role, backend):
            return False
        if not row.get("variant"):
            return True
        # Ruling 1/4: a variant row counts only as the per-backend file of an allowed role.
        return role in WEBGPU_FILE_ROLES and self.per_backend(role, backend)

    def error(self, session: dict, gate: str, role: str | None, options: set[str]) -> str | None:
        for e in self.r.get("errors", []):
            if (
                e.get("backend") == session["backend"]
                and e.get("isolated") == session["isolated"]
                and e.get("invocation_id") == session["invocation_id"]
                and e.get("gate") == gate
                and e.get("option") in options
                and (role is None or e.get("dtype") == self.file_dtype(role, session["backend"]))
            ):
                return e.get("error", "error")
        return None

    def row(self, session: dict, gate: str, option: str, metric: str, role: str | None) -> dict:
        """The deciding row; raises _Failed if its model errored, MeasurementError if absent."""
        backend = session["backend"]
        hits = [
            x
            for x in self.r.get("runs", [])
            if x["gate"] == gate
            and x["option"] == option
            and x["metric"] == metric
            and x["backend"] == backend
            and x["isolated"] == session["isolated"]
            and x.get("invocation_id") == session["invocation_id"]
            and self._accepts(x, role, backend)
        ]
        where = f"{gate} {option} {metric} {_name(backend, session['isolated'])}"
        if len(hits) > 1:
            raise MeasurementError(f"{len(hits)} rows for {where}")
        if not hits:
            err = self.error(session, gate, role, {option, "model"})
            if err:
                raise _Failed(f"{where}: did not run ({err})")
            raise MeasurementError(f"no row for {where} (and no recorded error)")
        x = hits[0]
        need = MIN_N.get(metric, 1)
        if x["n"] < need:
            raise MeasurementError(f"{where}: n={x['n']} < {need}")
        self.used.append(x)
        return x

    def bytes(self, role: str, backend: str) -> int:
        key = f"{role}@{self.file_dtype(role, backend)}"
        b = self.r.get("model_bytes", {}).get(key)
        if b is None:
            raise MeasurementError(f"no model_bytes for {key}")
        return int(b)


class _Failed(Exception):
    """An option's model did not run on a backend (recorded error): the option fails there."""


def _check_basis(sessions: list[dict]) -> None:
    bases = {s.get("load1_basis") for s in sessions}
    if len(bases) != 1:
        names = ", ".join(
            f"{_name(s['backend'], s['isolated'])}={s.get('load1_basis')}" for s in sessions
        )
        raise MeasurementError(f"sessions judged together mix load1_basis ({names}); re-measure")


def _mb(b: int) -> str:
    return f"{b / 1e6:.1f} MB"


class _Gate:
    """Collects one gate's per-option, per-backend outcomes."""

    def __init__(self, gate: str):
        self.gate = gate
        self.options: list[dict] = []
        self.chosen: str | None = None
        self.note: str = ""

    def judge(self, option: str, backend: str, checks: list[tuple[bool, str]]) -> bool:
        passed = all(ok for ok, _ in checks)
        self.options.append(
            {
                "option": option,
                "backend": backend,
                "passed": passed,
                "checks": [{"ok": ok, "detail": d} for ok, d in checks],
            }
        )
        return passed

    def as_dict(self) -> dict:
        return {
            "gate": self.gate,
            "chosen": self.chosen,
            "note": self.note,
            "options": self.options,
        }


def _run_checks(fn) -> list[tuple[bool, str]]:
    try:
        return fn()
    except _Failed as e:
        return [(False, str(e))]


# --- the gates ------------------------------------------------------------------------------


def _hosts_load(res: _Results) -> tuple[bool, str]:
    """Isolation's second test: every model host still loads under COOP + COEP."""
    roles_of = {"S1": ("embedder", "embedder_alt"), "S2": ("reranker",), "S3": ("colbert",)}
    load_row = {
        "embedder": ("S1", "E1"),
        "embedder_alt": ("S1", "E2"),
        "reranker": ("S2", "model"),
        "colbert": ("S3", "model"),
    }
    evidence = None
    for s in res.r.get("sessions", []):
        if not s["isolated"] or s.get("model_source") != "network":
            continue
        missing = []
        for gate in s.get("gates", ["S1", "S2", "S3"]):
            for role in roles_of.get(gate, ()):
                g, opt = load_row[role]
                try:
                    res.row(s, g, opt, "load_ms", role)
                except (_Failed, MeasurementError) as e:
                    missing.append(str(e))
        if not missing:
            evidence = s
            break
    if evidence is None:
        return False, "no isolated session loaded every retrieval model from the network"
    detail = (
        f"{_name(evidence['backend'], True)} (invocation {evidence['invocation_id']}) loaded "
        f"every retrieval model from the network under COOP + COEP"
    )
    for _, role in LLMS:
        m = res.r.get("answers", {}).get("models", {}).get(role)
        cold = (m or {}).get("cold") or {}
        if cold.get("isolated") and not cold.get("ok") and cold.get("error_kind") == "network":
            return False, f"{role} could not reach its hosts under isolation: {cold.get('error')}"
    llm_ok = [
        role
        for _, role in LLMS
        if ((res.r.get("answers", {}).get("models", {}).get(role) or {}).get("cold") or {}).get(
            "isolated"
        )
        and (res.r["answers"]["models"][role]["cold"]).get("ok")
    ]
    if llm_ok:
        detail += f"; {', '.join(llm_ok)} downloaded under isolation too"
    return True, detail


def _isolation(res: _Results) -> tuple[bool, _Gate]:
    g = _Gate("isolation")
    plain, iso = res.session("wasm", False), res.session("wasm", True)
    _check_basis([plain, iso])

    def checks():
        p = res.row(plain, "S2", "R30", "pairs_ms", "reranker")
        i = res.row(iso, "S2", "R30", "pairs_ms", "reranker")
        gain = round(1 - i["p50"] / p["p50"], 6)
        return [
            (
                gain >= ISOLATION_GAIN_MIN,
                (
                    f"cross-encoder R30 p50 {p['p50']:.0f} ms plain -> {i['p50']:.0f} ms isolated "
                    f"({gain:+.1%} faster; needs >= {ISOLATION_GAIN_MIN:.0%})"
                ),
            )
        ]

    passed = g.judge("COOP+COEP", "wasm", [*_run_checks(checks), _hosts_load(res)])
    g.chosen = "on" if passed else "off"
    return passed, g


def _s1(res: _Results, sessions: dict[str, dict]) -> tuple[str, _Gate]:
    g = _Gate("S1")
    rerank_bytes = {b: res.bytes("reranker", b) for b in BACKENDS}
    for option, role in EMBEDDERS:
        ok_all = True
        for b in BACKENDS:
            s = sessions[b]

            def checks(s=s, b=b, role=role, option=option):
                cos = res.row(s, "S1", option, "chunk_cosine_python", role)
                q = res.row(s, "S1", option, "query_embed_ms", role)
                f = res.row(s, "S1", option, "retrieval_fusion_ms", role)
                dt = res.file_dtype(role, b)
                out = [
                    (
                        cos["mean"] >= COSINE_MIN,
                        (
                            f"[{dt}] chunk cosine vs Python mean {cos['mean']:.4f} (>= {COSINE_MIN}; "
                            f"n={cos['n']})"
                        ),
                    ),
                    (
                        q["p50"] <= QUERY_EMBED_MS[b],
                        f"query embed p50 {q['p50']:.1f} ms (<= {QUERY_EMBED_MS[b]})",
                    ),
                    (
                        f["p50"] <= FUSION_MS[b],
                        f"retrieval + fusion p50 {f['p50']:.1f} ms (<= {FUSION_MS[b]})",
                    ),
                ]
                if res.per_backend(role, b):
                    xd = res.r.get("cross_dtype", {}).get(role)
                    if not xd:
                        raise MeasurementError(f"no cross_dtype for {role}")
                    m = xd["chunk_cosine"]["mean"]
                    out.append(
                        (
                            m >= CROSS_DTYPE_MIN,
                            (
                                f"{dt} vs pinned {res.file_dtype(role, 'wasm')} chunk cosine "
                                f"(Python) mean {m:.4f} (>= {CROSS_DTYPE_MIN})"
                            ),
                        )
                    )
                total = res.bytes(role, b) + rerank_bytes[b]
                out.append(
                    (
                        total <= CAP_BYTES,
                        (
                            f"download {role}@{dt} {_mb(res.bytes(role, b))} + reranker@"
                            f"{res.file_dtype('reranker', b)} {_mb(rerank_bytes[b])} = "
                            f"{_mb(total)} (<= {_mb(CAP_BYTES)})"
                        ),
                    )
                )
                return out

            ok_all &= g.judge(option, b, _run_checks(checks))
        if ok_all:
            g.chosen = role
            return role, g
    raise SpikeNoGo("no embedder passes S1 on both backends: stop and ask the owner")


def _s2(res: _Results, sessions: dict[str, dict]) -> tuple[int, bool, _Gate]:
    g = _Gate("S2")
    for depth in (30, 20):
        option = f"R{depth}"
        ok_all = True
        for b in BACKENDS:
            s = sessions[b]

            def checks(s=s, b=b, option=option):
                ms = res.row(s, "S2", option, "pairs_ms", "reranker")
                ov = res.row(s, "S2", option, "top8_overlap_python", "reranker")
                dt = res.file_dtype("reranker", b)
                return [
                    (
                        ms["p50"] <= PAIRS_MS[b],
                        f"[{dt}] {option[1:]} pairs p50 {ms['p50']:.0f} ms (<= {PAIRS_MS[b]})",
                    ),
                    (
                        ov["p50"] >= RERANK_OVERLAP_MIN,
                        (
                            f"top-8 overlap with Python p50 {ov['p50']:.3f} (mean {ov['mean']:.3f}; "
                            f">= {RERANK_OVERLAP_MIN})"
                        ),
                    ),
                ]

            ok_all &= g.judge(option, b, _run_checks(checks))
        if ok_all:
            g.chosen = f"depth {depth}"
            return depth, False, g
    g.chosen = "depth 20, progressive"
    g.note = "every option missed: R20 with progressive rendering; the budget miss is recorded"
    return 20, True, g


def _s3(res: _Results, sessions: dict[str, dict], embedder: str) -> tuple[str, _Gate]:
    g = _Gate("S3")
    base = {b: res.bytes(embedder, b) + res.bytes("reranker", b) for b in BACKENDS}
    gz = res.r.get("sizes", {}).get(LI1_FILE)
    for option, name in (("LI1", "browser-1bit"), ("LI2", "browser-onthefly")):
        ok_all = True
        for b in BACKENDS:
            s = sessions[b]

            def checks(s=s, b=b, option=option):
                tok = res.row(s, "S3", "model", "query_token_cosine_pylate", "colbert")
                dt = res.file_dtype("colbert", b)
                out = [
                    (
                        tok["mean"] >= TOKEN_COSINE_MIN,
                        (
                            f"[{dt}] runs in Transformers.js; query-token cosine vs PyLate mean "
                            f"{tok['mean']:.4f} (>= {TOKEN_COSINE_MIN})"
                        ),
                    )
                ]
                files = res.bytes("colbert", b)
                if option == "LI1":
                    if gz is None:
                        raise MeasurementError(f"no size for {LI1_FILE}")
                    ov = res.row(s, "S3", "LI1", "top10_overlap_1bit_vs_fp32", "colbert")
                    ms = res.row(s, "S3", "LI1", "encode_maxsim50_ms", "colbert")
                    files += int(gz)
                    out += [
                        (
                            gz <= LI1_FILE_MAX,
                            f"1-bit file {gz / 1e6:.2f} MB gzip (<= {LI1_FILE_MAX / 1e6:.0f} MB)",
                        ),
                        (
                            ov["p50"] >= LI1_OVERLAP_MIN,
                            (
                                f"1-bit vs fp32 top-10 overlap p50 {ov['p50']:.3f} (mean "
                                f"{ov['mean']:.3f}; >= {LI1_OVERLAP_MIN})"
                            ),
                        ),
                        (
                            ms["p50"] <= LI1_MS[b],
                            f"encode + MaxSim over 50 p50 {ms['p50']:.1f} ms (<= {LI1_MS[b]})",
                        ),
                    ]
                else:
                    ms = res.row(s, "S3", "LI2", "encode30_maxsim_ms", "colbert")
                    out.append(
                        (
                            ms["p50"] <= LI2_MS[b],
                            f"encode 30 + MaxSim p50 {ms['p50']:.0f} ms (<= {LI2_MS[b]})",
                        )
                    )
                total = base[b] + files
                out.append(
                    (
                        total <= CAP_BYTES,
                        (
                            f"download {embedder} + reranker {_mb(base[b])} + late-interaction "
                            f"files {_mb(files)} = {_mb(total)} (<= {_mb(CAP_BYTES)})"
                        ),
                    )
                )
                return out

            ok_all &= g.judge(option, b, _run_checks(checks))
        if ok_all:
            g.chosen = name
            return name, g
    g.chosen = "offline"
    g.note = "LI0: measured offline only; the app never names it (pre-flight M5)"
    return "offline", g


def _s4(res: _Results) -> tuple[list[str], list[dict], _Gate]:
    g = _Gate("S4")
    answers = res.r.get("answers")
    if not answers or "models" not in answers:
        raise MeasurementError("results lack an answers section; run web/spike/answer.spec.ts")
    offer, used = [], []
    for option, role in LLMS:
        m = answers["models"].get(role)
        if m is None:
            raise MeasurementError(f"answers lack {role}")
        cold, warm = m.get("cold") or {}, m.get("warm") or {}
        if not cold.get("ok") or not warm.get("ok"):
            err = cold.get("error") or warm.get("error") or "not loaded"
            g.judge(option, "webgpu", [(False, f"{role}: load failure ({err})")])
            continue
        qs = m.get("questions", [])
        if len(qs) != QUESTIONS:
            raise MeasurementError(f"{role}: {len(qs)} answers, need {QUESTIONS} questions")
        used += [{"role": role, **q} for q in qs]
        first = statistics.median(q["first_token_ms"] for q in qs)
        total = statistics.median(q["total_ms"] for q in qs)
        prompt = max(q["prompt_tokens"] for q in qs)
        out_tok = max(q["completion_tokens"] for q in qs)
        valid = sum(1 for q in qs if q["schema_valid"])
        if g.judge(
            option,
            "webgpu",
            [
                (True, f"{role} cached: warm load {warm['ms'] / 1000:.1f} s"),
                (
                    prompt <= PROMPT_TOKENS_MAX,
                    f"6-chunk prompt max {prompt} tokens (<= {PROMPT_TOKENS_MAX})",
                ),
                (
                    out_tok <= OUTPUT_TOKENS_MAX,
                    f"output max {out_tok} tokens (<= {OUTPUT_TOKENS_MAX})",
                ),
                (first <= FIRST_TOKEN_MS, f"first token p50 {first / 1000:.2f} s (<= 3 s)"),
                (total <= TOTAL_MS, f"total p50 {total / 1000:.2f} s (<= 15 s)"),
                (
                    valid >= SCHEMA_VALID_MIN,
                    f"schema-valid JSON {valid}/{len(qs)} (>= {SCHEMA_VALID_MIN})",
                ),
            ],
        ):
            offer.append(role)
    g.chosen = ", ".join(offer) if offer else "W0 (no on-device answers)"
    return offer, used, g


def _provisional(used_rows: list[dict], used_answers: list[dict]) -> str | None:
    flagged = []
    seen = set()
    for x in used_rows:
        key = id(x)
        if key in seen or not x.get("load_flag"):
            continue
        seen.add(key)
        flagged.append(
            f"{x['gate']} {x['option']} {x['metric']} {_name(x['backend'], x['isolated'])} "
            f"(load1 {x.get('load1')})"
        )
    for q in used_answers:
        if q.get("load_flag"):
            flagged.append(f"S4 {q['role']} {q['id']} (load1 {q.get('load1')})")
    if not flagged:
        return None
    n_used = len({id(x) for x in used_rows}) + len(used_answers)
    shown = "; ".join(flagged[:8]) + ("; ..." if len(flagged) > 8 else "")
    return (
        f"{len(flagged)} of {n_used} deciding measurements ran at load1 at or above the "
        f"session threshold on a shared machine: {shown}"
    )


def decide(results: dict) -> BrowserConfig:
    """Apply the G1 table to the spike results. Pure: reads only `results`."""
    res = _Results(results)
    isolation, g_iso = _isolation(res)
    sessions = {b: res.session(b, isolation) for b in BACKENDS}
    _check_basis(list(sessions.values()))
    embedder, g1 = _s1(res, sessions)
    depth, progressive, g2 = _s2(res, sessions)
    late, g3 = _s3(res, sessions, embedder)
    offer, used_answers, g4 = _s4(res)
    default = "llm_main" if "llm_main" in offer else (offer[0] if offer else None)
    evidence = sorted(h for h in results.get("hosts", []) if not h.startswith("localhost"))
    # Ruling 6: the hosts WebLLM's own downloads contacted (every measured model, offered or
    # not). They are needed only when llm.offer is non-empty; under W0 no LLM is downloaded.
    llm_hosts = sorted(
        {
            h
            for m in results["answers"]["models"].values()
            for h in (m.get("cold") or {}).get("hosts", [])
            if not h.startswith("localhost")
        }
    )
    reason = _provisional(res.used, used_answers)
    return BrowserConfig(
        embedder_role=embedder,
        reranker_depth=depth,
        reranker_progressive=progressive,
        late_interaction=late,
        llm_offer=tuple(offer),
        llm_default=default,
        isolation=isolation,
        evidence_hosts=tuple(evidence),
        llm_hosts=tuple(llm_hosts),
        provisional=reason is not None,
        provisional_reason=reason,
        gates=tuple(g.as_dict() for g in (g_iso, g1, g2, g3, g4)),
    )


def explain(cfg: BrowserConfig) -> str:
    """Markdown: per gate, the chosen option and each option's measured checks per backend."""
    lines = []
    for g in cfg.gates:
        lines.append(f"### {g['gate']}: {g['chosen']}")
        if g["note"]:
            lines.append(f"{g['note']}.")
        lines.append("")
        lines.append("| Option | Backend | Pass | Checks |")
        lines.append("|---|---|---|---|")
        for o in g["options"]:
            checks = "<br>".join(("✓ " if c["ok"] else "✗ ") + c["detail"] for c in o["checks"])
            lines.append(
                f"| {o['option']} | {o['backend']} | {'yes' if o['passed'] else 'no'} | {checks} |"
            )
        lines.append("")
    if cfg.provisional:
        lines.append(f"**Provisional:** {cfg.provisional_reason}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m inforce.browser_config", description=__doc__)
    ap.add_argument("--results", required=True, help="spike results JSON")
    ap.add_argument("--write", help="write the config here (e.g. config/browser.json)")
    ap.add_argument(
        "--record", help="rewrite the generated block of this decision record (markdown)"
    )
    args = ap.parse_args(argv)
    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    try:
        cfg = decide(results)
    except SpikeNoGo as e:
        print(f"G1 no-go: {e}", file=sys.stderr)
        raise SystemExit(2) from e
    except MeasurementError as e:
        print(f"cannot decide G1: {e}", file=sys.stderr)
        raise SystemExit(3) from e
    print(explain(cfg))
    text = json.dumps(cfg.to_dict(), indent=2) + "\n"
    if args.write:
        Path(args.write).parent.mkdir(parents=True, exist_ok=True)
        Path(args.write).write_text(text, encoding="utf-8")
        print(f"wrote {args.write}")
    else:
        print(text)
    if args.record:
        from inforce import decision_record

        decision_record.update(args.record, results, cfg)
        print(f"updated {args.record}")


if __name__ == "__main__":
    main()
