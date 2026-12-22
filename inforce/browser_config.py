"""Gate G1, the browser-spike decision: turn the spike's measured results into
config/browser.json.

Labels: S1 is the embedder gate (options E1 `embedder`, E2 `embedder_alt`), S2 the reranker
gate (R20/R30: reranking depth 20 or 30), S3 the late-interaction gate (LI1: a 1-bit index in
the browser; LI2: encoding on the fly in the browser; LI0: offline only) and S4 the on-device
answer gate (W1 `llm_main`, W2 `llm_small`, W0: no answer model).

`decide(results)` is pure: it reads only the results dict that web/spike/run.spec.ts and
web/spike/answer.spec.ts write (docs/decisions/0001-browser-spike.json) and applies the gates'
pass criteria (the tables in docs/decisions/0001-browser-spike.md) and these rules:

- S1-S3 and isolation must pass on both backends (WebGPU and WASM), since a visitor may get
  either; S4 is WebGPU only, since WASM is far too slow for a language model.
- p50 decides timings and overlaps; cosines are judged on their mean.
- Isolation is decided first, because it applies site-wide; S1-S3 are then judged on the sessions
  served that way (isolated sessions if isolation passes, plain ones if not).
- Only the reranker has a per-backend file
  (`backend_files`, from models.lock.json `webgpu`: fp16, used on WebGPU with shader-f16); on
  WebGPU it is judged on that file. Every other row must be the pinned file (`variant` false): the
  embedders use their pinned q8 file on both backends (so the query and the offline q8 index come
  from one file), and ColBERT its int8 file. A per-backend file for any other role is refused.
- Cap: everything evidence mode downloads automatically per visit counts against 100 MB, since
  that is what a visitor pays for before seeing an answer (1e6 bytes each): the model files
  (`model_bytes`), the ORT runtime (`sizes` "ort/..."), the data and index files (`sizes`: chunks,
  BM25, the chosen embedder's dense index, the 1-bit file for LI1) and the page JS (`sizes`
  "spike_js", standing in for the app's). Options are tried in table order and one that pushes the
  total over fails. The opt-in answer models (and their page JS) are outside the cap.
- Only rows of the session of record (same invocation_id) count, so one run's conditions hold
  for a whole decision; sessions judged together must share one load1_basis, since load measured
  at a block's start and at its end are not comparable; cosine rows are not assumed to have 30
  runs.
- Load: the machine is shared, so the decision is provisional if a deciding
  timing row ran at load1 >= its session's threshold (`load_flag`; cosines, overlaps and the
  load_ms presence check do not count, since load does not move them), or if any session of record
  (or answer model's warm run) raised load_max above 4 but started at load1 >= its start_max.
- allowed_hosts: CSP `connect-src` sources, taken from the CSP the spike ran under
  (`method.csp`, zero violations): every source in the family (registrable domain) of a host
  that was contacted. `evidence` uses the hosts of the isolated network session that the
  isolation host check accepts; `llm` the hosts the answer models' downloads contacted, recorded
  even under W0, so offering a model later needs no new measurement. Wildcard sources are broad,
  so the loader must check each file's sha256 from models.lock.json.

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
CAP_BYTES = 100_000_000  # 100 MB per visit, automatic, evidence mode
# Only the reranker gains from an fp16 WebGPU file; the embedders keep one q8 file on both
# backends so queries match the offline q8 index built from the same file.
WEBGPU_FILE_ROLES = {"reranker"}
# What else evidence mode downloads on every visit (keys of results["sizes"], gzip bytes).
RUNTIME_PREFIX = "ort/"
DATA_FILES = ("chunks.json", "bm25.bin", "bm25-vocab.json")  # + dense_<embedder>.bin
APP_JS = "spike_js"
# TODO: a build-time test_size_cap should enforce this same full total on the real app build
# (its JS, runtime and the full corpus's data files), which will grow past the spike's numbers.

# S1 embedder
EMBEDDERS = (("E1", "embedder"), ("E2", "embedder_alt"))
COSINE_MIN = 0.99
QUERY_EMBED_MS = {"webgpu": 50, "wasm": 150}
FUSION_MS = {"webgpu": 150, "wasm": 300}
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

# Least runs a deciding row needs (one warm-up plus 30 runs; 200 chunks for the chunk cosine;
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


# Rows whose value load can move: only these count towards a provisional decision.
TIMING_METRICS = {
    "query_embed_ms",
    "retrieval_fusion_ms",
    "pairs_ms",
    "encode_maxsim50_ms",
    "encode30_maxsim_ms",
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
        for role, files in self.backend_files.items():
            if files["webgpu"] != files["wasm"] and role not in WEBGPU_FILE_ROLES:
                raise MeasurementError(
                    f"{role} has a per-backend file ({files['webgpu']}); only "
                    f"{sorted(WEBGPU_FILE_ROLES)} may"
                )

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
        # A variant row counts only as the per-backend file of an allowed role.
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


def download_parts(results: dict, backend: str, embedder: str, late: str = "offline") -> dict:
    """What evidence mode downloads automatically per visit on `backend`:
    {"models": [(role@dtype, bytes)], "runtime", "data", "page_js", "total"} in bytes."""
    sizes = results.get("sizes", {})
    runtime = sum(int(v) for k, v in sizes.items() if k.startswith(RUNTIME_PREFIX))
    if not runtime:
        raise MeasurementError("no runtime sizes (sizes 'ort/...') in the results")
    data = [*DATA_FILES, f"dense_{embedder}.bin", *([LI1_FILE] if late == "browser-1bit" else [])]
    missing = [f for f in [*data, APP_JS] if f not in sizes]
    if missing:
        raise MeasurementError(f"the results' sizes lack {missing}")
    models = []
    for role in [embedder, "reranker", *(["colbert"] if late != "offline" else [])]:
        key = f"{role}@{results['backend_files'][role][backend]}"
        b = results.get("model_bytes", {}).get(key)
        if b is None:
            raise MeasurementError(f"no model_bytes for {key}")
        models.append((key, int(b)))
    parts = {
        "models": models,
        "runtime": runtime,
        "data": sum(int(sizes[f]) for f in data),
        "page_js": int(sizes[APP_JS]),
    }
    parts["total"] = sum(b for _, b in models) + parts["runtime"] + parts["data"] + parts["page_js"]
    return parts


def _download(res: _Results, backend: str, embedder: str, late: str = "offline") -> tuple[int, str]:
    p = download_parts(res.r, backend, embedder, late)
    files = " + ".join(f"{k} {_mb(b)}" for k, b in p["models"])
    return p["total"], (
        f"download {files} + runtime {_mb(p['runtime'])} + data {_mb(p['data'])} + page JS "
        f"{_mb(p['page_js'])} = {_mb(p['total'])} (<= {_mb(CAP_BYTES)})"
    )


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


def _network_session(res: _Results, isolated: bool) -> dict | None:
    """The first session of record with this isolation that loaded every model it measured from
    the network (its load_ms rows are present), or None."""
    roles_of = {"S1": ("embedder", "embedder_alt"), "S2": ("reranker",), "S3": ("colbert",)}
    load_row = {
        "embedder": ("S1", "E1"),
        "embedder_alt": ("S1", "E2"),
        "reranker": ("S2", "model"),
        "colbert": ("S3", "model"),
    }
    for s in res.r.get("sessions", []):
        if s["isolated"] != isolated or s.get("model_source") != "network":
            continue
        try:
            for gate in s.get("gates", ["S1", "S2", "S3"]):
                for role in roles_of.get(gate, ()):
                    g, opt = load_row[role]
                    res.row(s, g, opt, "load_ms", role)
        except (_Failed, MeasurementError):
            continue
        return s
    return None


def _hosts_load(res: _Results) -> tuple[bool, str]:
    """Isolation's second test: every model host still loads under COOP + COEP."""
    evidence = _network_session(res, True)
    if evidence is None:
        return False, "no isolated session loaded every retrieval model from the network"
    violations = [
        v
        for v in res.r.get("csp_violations", [])
        if v.get("invocation_id") in (None, evidence["invocation_id"])
    ]
    if violations:
        return False, f"{len(violations)} CSP violations in the isolated network session"
    detail = (
        f"{_name(evidence['backend'], True)} (invocation {evidence['invocation_id']}) loaded "
        f"every retrieval model from the network under COOP + COEP, with no CSP violation"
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


def _connect_src(csp: str | None) -> list[str]:
    for directive in (csp or "").split(";"):
        parts = directive.split()
        if parts and parts[0] == "connect-src":
            return [x for x in parts[1:] if x.startswith("https://")]
    raise MeasurementError("the results lack the spike's CSP (method.csp) with a connect-src")


def _family(host: str) -> str:
    """Registrable domain of the hosts seen (all are <name>.<tld>): the last two labels."""
    return ".".join(host.split(".")[-2:])


def _csp_sources(csp: str | None, hosts: list[str], what: str) -> tuple[str, ...]:
    """The CSP connect-src sources in the family of each contacted host."""
    sources = _connect_src(csp)

    def allows(src: str, host: str) -> bool:
        d = src.removeprefix("https://")
        return host.endswith(d[1:]) if d.startswith("*.") else host == d

    hosts = [h for h in hosts if not h.startswith("localhost")]
    for h in hosts:
        if not any(allows(src, h) for src in sources):
            raise MeasurementError(f"{what} host {h} is not allowed by the spike's CSP connect-src")
    families = {_family(h) for h in hosts}
    return tuple(
        src
        for src in sources
        if _family(src.removeprefix("https://").removeprefix("*.")) in families
    )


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
                total, detail = _download(res, b, role)
                out.append((total <= CAP_BYTES, detail))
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
    gz = res.r.get("sizes", {}).get(LI1_FILE)
    for option, name in (("LI1", "browser-1bit"), ("LI2", "browser-onthefly")):
        ok_all = True
        for b in BACKENDS:
            s = sessions[b]

            def checks(s=s, b=b, option=option, name=name):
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
                if option == "LI1":
                    if gz is None:
                        raise MeasurementError(f"no size for {LI1_FILE}")
                    ov = res.row(s, "S3", "LI1", "top10_overlap_1bit_vs_fp32", "colbert")
                    ms = res.row(s, "S3", "LI1", "encode_maxsim50_ms", "colbert")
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
                total, detail = _download(res, b, embedder, name)
                out.append((total <= CAP_BYTES, detail))
                return out

            ok_all &= g.judge(option, b, _run_checks(checks))
        if ok_all:
            g.chosen = name
            return name, g
    g.chosen = "offline"
    g.note = "LI0: measured offline only; the app never names it"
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


def _provisional(
    sessions: list[tuple[str, dict]], used_rows: list[dict], used_answers: list[dict]
) -> str | None:
    """Why the decision is provisional because of machine load, or None."""
    parts = []
    for name, s in sessions:
        load_max, start_max = s.get("load_max") or 4, s.get("start_max") or 4
        start = s.get("load1_start")
        if load_max > 4 and start is not None and start >= start_max:
            parts.append(
                f"{name} raised its load threshold to {load_max} but started at load1 {start} "
                f"(start threshold {start_max})"
            )
    timing = {id(x): x for x in used_rows if x["metric"] in TIMING_METRICS}
    flagged = [
        f"{x['gate']} {x['option']} {x['metric']} {_name(x['backend'], x['isolated'])} "
        f"(load1 {x.get('load1')})"
        for x in timing.values()
        if x.get("load_flag")
    ]
    flagged += [
        f"S4 {q['role']} {q['id']} (load1 {q.get('load1')})"
        for q in used_answers
        if q.get("load_flag")
    ]
    if flagged:
        shown = "; ".join(flagged[:8]) + ("; ..." if len(flagged) > 8 else "")
        parts.append(
            f"{len(flagged)} of {len(timing) + len(used_answers)} deciding timing measurements "
            f"ran at load1 at or above the session threshold on a shared machine: {shown}"
        )
    return "; ".join(parts) if parts else None


def decide(results: dict) -> BrowserConfig:
    """Apply the gates' pass criteria to the spike results. Pure: reads only `results`."""
    res = _Results(results)
    isolation, g_iso = _isolation(res)
    sessions = {b: res.session(b, isolation) for b in BACKENDS}
    _check_basis(list(sessions.values()))
    embedder, g1 = _s1(res, sessions)
    depth, progressive, g2 = _s2(res, sessions)
    late, g3 = _s3(res, sessions, embedder)
    offer, used_answers, g4 = _s4(res)
    default = "llm_main" if "llm_main" in offer else (offer[0] if offer else None)
    # Evidence hosts from the isolated network session the host check accepts
    # (else a plain network session; else, with no network evidence at all, the hosts the judged
    # sessions contacted), as the CSP sources the spike ran under.
    src = _network_session(res, True) or _network_session(res, False)
    seen = (
        src.get("hosts", [])
        if src
        else sorted({h for x in sessions.values() for h in x.get("hosts", [])})
    )
    csp = results.get("method", {}).get("csp")
    evidence = _csp_sources(csp, seen, "evidence")
    # The hosts WebLLM's own downloads contacted (every measured model, offered or
    # not). They are needed only when llm.offer is non-empty; under W0 no LLM is downloaded.
    llm_seen = sorted(
        {
            h
            for m in results["answers"]["models"].values()
            for h in (m.get("cold") or {}).get("hosts", [])
        }
    )
    llm_hosts = _csp_sources(results["answers"].get("csp") or csp, llm_seen, "answer-model")
    # Every session of record, and each answer model's warm run (S4's timed questions).
    runs = [
        (f"session {_name(x['backend'], x['isolated'])}", x) for x in results.get("sessions", [])
    ]
    runs += [
        (f"S4 {role} warm run", m["warm"])
        for role, m in results["answers"]["models"].items()
        if m.get("warm")
    ]
    reason = _provisional(runs, res.used, used_answers)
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
