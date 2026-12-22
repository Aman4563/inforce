/**
 * Runs the retrieval spike (gates S1–S3: embedder, reranker, late interaction) in Chrome on
 * WebGPU and on WASM (navigator.gpu removed),
 * each served plain and with COOP same-origin + COEP credentialless, and writes the results JSON.
 *
 *   cd web && npx playwright test spike/run.spec.ts --project=spike-chrome
 *
 * Env:
 * - SPIKE_SESSIONS: comma list of webgpu, wasm, webgpu-iso, wasm-iso (default all four; "+iso" is
 *   accepted too). Only these sessions are measured.
 * - SPIKE_RUNS: timed runs per metric after one warm-up (default 30).
 * - SPIKE_VARIANTS: which sessions also measure the fp16/fp32 variant files: unset = plain WebGPU
 *   only; "1" = every session, isolated ones included; "webgpu" = both WebGPU sessions; "0" = none.
 * - SPIKE_MODELS: "disk" (default) serves the pinned files from .models/ through request routing,
 *   so nothing is downloaded; "network" fetches them from huggingface.co.
 * - SPIKE_START_MAX (default 4), SPIKE_MAX_WAIT_MIN (default 30): each session first waits, up to
 *   its own SPIKE_MAX_WAIT_MIN budget, for the 1-minute load average to drop below SPIKE_START_MAX,
 *   then starts anyway.
 * - SPIKE_LOAD_MAX (default 4): the per-block threshold (set from the idle calibration run, which
 *   shows how far a session pushes load1 itself). SPIKE_BLOCK_WAIT_S (default 90): before every block the page waits up to
 *   that long for load1 < SPIKE_LOAD_MAX (the spike's own previous block can push it up), then
 *   starts anyway. Every row's load1 is sampled just before its block; the row gets load_flag true
 *   when that value is at or above SPIKE_LOAD_MAX. load1_end is information only.
 * - SPIKE_OUT (default ../docs/decisions/0001-browser-spike.json). An existing file is merged:
 *   sessions not measured now are kept, and a session measured again moves, with its rows, to
 *   `replaced` instead of being overwritten. Top-level sections this runner does not write (such
 *   as `answers`, from answer.spec.ts) are carried over. SPIKE_FRESH=1 starts a new file.
 * - SPIKE_GATES: comma list of S1, S2, S3 (default all), for quick checks.
 *
 * Every session records invocation_id, code_rev (git HEAD; code_dirty if web/, spike/ or
 * models.lock.json differ from it), its gates, runs, load threshold and the hosts it contacted.
 * Plain and isolated sessions use separate browser contexts.
 */
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { expect, test } from "@playwright/test";
import { SPIKE_CHROME_ARGS } from "../playwright.config";
import { SPIKE_CSP } from "../vite.config";
import { type DiskStats, type Lock, checkModelsOnDisk, serveModelsFromDisk } from "./serve-models";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO = path.resolve(WEB, "..");
const LOCK = JSON.parse(fs.readFileSync(path.join(REPO, "models.lock.json"), "utf8")) as Lock;
const MODELS_DIR = path.join(REPO, ".models");

type Backend = "webgpu" | "wasm";
type SessionKey = { backend: Backend; isolated: boolean };

function parseSessions(spec: string): SessionKey[] {
  return spec.split(",").map((raw) => {
    const m = /^(webgpu|wasm)(?:[-+](iso))?$/.exec(raw.trim());
    if (!m) throw new Error(`SPIKE_SESSIONS: unknown session "${raw}" (use webgpu, wasm, webgpu-iso, wasm-iso)`);
    return { backend: m[1] as Backend, isolated: m[2] === "iso" };
  });
}
function variantsFor(spec: string | undefined, s: SessionKey): boolean | undefined {
  if (spec === undefined || spec === "") return undefined; // retrieval.ts default: plain WebGPU only
  if (spec === "1" || spec === "all") return true;
  if (spec === "0" || spec === "none") return false;
  if (spec === "webgpu") return s.backend === "webgpu";
  throw new Error(`SPIKE_VARIANTS: unknown value "${spec}" (use 1, webgpu or 0)`);
}
const sessionName = (s: SessionKey) => `${s.backend}${s.isolated ? "-iso" : ""}`;
const same = (a: SessionKey, b: SessionKey) => a.backend === b.backend && a.isolated === b.isolated;

const RUNS = Number(process.env.SPIKE_RUNS ?? 30);
const OUT = path.resolve(WEB, process.env.SPIKE_OUT ?? "../docs/decisions/0001-browser-spike.json");
const LOAD_MAX = Number(process.env.SPIKE_LOAD_MAX ?? 4);
const START_MAX = Number(process.env.SPIKE_START_MAX ?? 4);
const MAX_WAIT_MIN = Number(process.env.SPIKE_MAX_WAIT_MIN ?? 30);
const BLOCK_WAIT_S = Number(process.env.SPIKE_BLOCK_WAIT_S ?? 90);
const FRESH = process.env.SPIKE_FRESH === "1";
const SESSIONS = parseSessions(process.env.SPIKE_SESSIONS ?? "webgpu,wasm,webgpu-iso,wasm-iso");
const VARIANTS = process.env.SPIKE_VARIANTS;
const MODELS = process.env.SPIKE_MODELS ?? "disk";
if (MODELS !== "disk" && MODELS !== "network") throw new Error(`SPIKE_MODELS: use disk or network, not "${MODELS}"`);
const GATES = (process.env.SPIKE_GATES ?? "S1,S2,S3").split(",").map((g) => g.trim());

const INVOCATION_ID = `${new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z")}-${crypto.randomBytes(2).toString("hex")}`;
const git = (...args: string[]) => execFileSync("git", args, { cwd: REPO }).toString().trim();
const CODE_REV = git("rev-parse", "HEAD");
// Code paths only: the results file this runner writes is tracked too, and must not count.
const CODE_PATHS = ["web", "spike", "models.lock.json"];
const CODE_DIRTY = git("status", "--porcelain", "--untracked-files=normal", "--", ...CODE_PATHS) !== "";

// The metrics each gate must record, as [gate, option, metric]. Options: E1 and E2 are the
// two embedders (`embedder`, `embedder_alt`); R20 and R30 rerank the top 20 or 30; LI1 is
// late interaction on a 1-bit index in the browser, LI2 encodes the top 30 on the fly.
const REQUIRED: [string, string, string][] = (
  [
    ["S1", "E1", "query_embed_ms"], ["S1", "E1", "chunk_cosine_python"], ["S1", "E1", "retrieval_fusion_ms"],
    ["S1", "E2", "query_embed_ms"], ["S1", "E2", "chunk_cosine_python"], ["S1", "E2", "retrieval_fusion_ms"],
    ["S2", "R30", "pairs_ms"], ["S2", "R30", "top8_overlap_python"],
    ["S2", "R20", "pairs_ms"], ["S2", "R20", "top8_overlap_python"],
    ["S3", "model", "query_token_cosine_pylate"],
    ["S3", "LI1", "encode_maxsim50_ms"], ["S3", "LI1", "top10_overlap_1bit_vs_fp32"],
    ["S3", "LI2", "encode30_maxsim_ms"],
  ] as [string, string, string][]
).filter(([gate]) => GATES.includes(gate));

const load1 = () => Math.round(os.loadavg()[0] * 100) / 100;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Waits up to this session's own budget for load1 < START_MAX. */
async function waitForQuietMachine(name: string): Promise<{ load1_start: number; waited_min: number; load_flag: boolean }> {
  const t0 = Date.now();
  while (load1() >= START_MAX && Date.now() - t0 < MAX_WAIT_MIN * 60_000) {
    console.log(`[${name}] load1 ${load1()} >= ${START_MAX}; waiting (${((Date.now() - t0) / 60_000).toFixed(1)} min)`);
    await sleep(30_000);
  }
  const l = load1();
  console.log(`[${name}] starting at load1 ${l}`);
  return { load1_start: l, waited_min: Math.round((Date.now() - t0) / 6_000) / 10, load_flag: l >= START_MAX };
}

/** Before a block: waits up to BLOCK_WAIT_S for load1 < LOAD_MAX, then returns load1 and the wait. */
async function waitQuietBlock(): Promise<{ load1: number; waited_s: number }> {
  const t0 = Date.now();
  while (load1() >= LOAD_MAX && Date.now() - t0 < BLOCK_WAIT_S * 1000) await sleep(5_000);
  return { load1: load1(), waited_s: Math.round((Date.now() - t0) / 100) / 10 };
}

/** Cosine of the pinned-dtype vs WebGPU-dtype Python vectors (py_dense.json), for each role with a
 * WebGPU file and Python vectors: what a WebGPU query would see against the offline index built
 * from the pinned file. Only the reranker has a WebGPU file, so this is
 * empty; the committed cross_dtype describes the embedders' fp16 files, now variants. */
function crossDtype(dataDir: string): Record<string, unknown> {
  const py = JSON.parse(fs.readFileSync(path.join(dataDir, "py_dense.json"), "utf8")) as Record<string, { chunks: number[][]; queries: number[][] }>;
  const cos = (a: number[], b: number[]) => {
    let ab = 0, aa = 0, bb = 0;
    for (let i = 0; i < a.length; i++) { ab += a[i] * b[i]; aa += a[i] * a[i]; bb += b[i] * b[i]; }
    return ab / Math.sqrt(aa * bb);
  };
  const stats = (xs: number[]) => {
    const s = [...xs].sort((x, y) => x - y);
    const r = (x: number) => Math.round(x * 1e6) / 1e6;
    return { mean: r(s.reduce((a, b) => a + b, 0) / s.length), min: r(s[0]), p50: r(s[Math.floor((s.length - 1) / 2)]), n: s.length };
  };
  const out: Record<string, unknown> = {};
  for (const [role, e] of Object.entries(LOCK)) {
    const w = e.webgpu;
    const pinnedVecs = py[role];
    const webgpuVecs = w ? py[`${role}@${w.dtype}`] : undefined;
    if (!w || !pinnedVecs || !webgpuVecs) continue;
    out[role] = {
      pinned_dtype: e.dtype,
      webgpu_dtype: w.dtype,
      source: "web/spike/data/py_dense.json (Python onnxruntime, same pinned revision)",
      chunk_cosine: stats(pinnedVecs.chunks.map((v, i) => cos(v, webgpuVecs.chunks[i]))),
      query_cosine: stats(pinnedVecs.queries.map((v, i) => cos(v, webgpuVecs.queries[i]))),
    };
  }
  return out;
}

function gz(file: string): number {
  return zlib.gzipSync(fs.readFileSync(file), { level: 9 }).length;
}

function pkgVersion(name: string): string {
  return JSON.parse(fs.readFileSync(path.join(WEB, "node_modules", name, "package.json"), "utf8")).version;
}

function deviceName(): string {
  const cpu = execFileSync("sysctl", ["-n", "machdep.cpu.brand_string"]).toString().trim().replace(/^Apple /, "");
  const gb = Math.round(Number(execFileSync("sysctl", ["-n", "hw.memsize"]).toString()) / 2 ** 30);
  return `${cpu} ${gb} GB`;
}

type Row = Record<string, unknown> & SessionKey;

/** Top-level keys this runner writes; any other key in an existing results file is carried over. */
const OWN_KEYS = new Set([
  "device", "os", "chrome", "transformersjs", "onnxruntime_web", "webllm", "date", "method", "sessions", "runs",
  "sizes", "backend_files", "cross_dtype", "model_bytes", "model_files", "hosts", "hosts_detail", "csp_violations",
  "failed_requests", "errors", "replaced", "invocations",
]);

test("retrieval models on WebGPU and WASM, plain and isolated", async ({ browser }) => {
  if (MODELS === "disk") {
    checkModelsOnDisk(LOCK, MODELS_DIR, SESSIONS.some((s) => variantsFor(VARIANTS, s) ?? (s.backend === "webgpu" && !s.isolated)));
  }
  const disk: DiskStats = { served: 0, bytes: 0, not_in_lock: [], sha_mismatch: [], unpinned_probes: [] };
  const networkHosts = new Set<string>(); // includes redirect hops, which resource timing hides
  let sessionHosts = new Set<string>(); // hosts contacted during the current session
  const failedRequests: Record<string, unknown>[] = []; // per context (plain or isolated)
  const contexts = new Map<boolean, Awaited<ReturnType<typeof browser.newContext>>>();
  const contextFor = async (isolated: boolean) => {
    if (!contexts.has(isolated)) {
      const c = await browser.newContext();
      if (MODELS === "disk") await serveModelsFromDisk(c, LOCK, MODELS_DIR, disk);
      c.on("request", (r) => {
        const h = new URL(r.url()).host;
        networkHosts.add(h);
        sessionHosts.add(h);
      });
      c.on("response", (r) => {
        if (r.status() >= 400) failedRequests.push({ url: r.url(), status: r.status(), isolated, invocation_id: INVOCATION_ID });
      });
      contexts.set(isolated, c);
    }
    return contexts.get(isolated)!;
  };

  const sessions: Row[] = [];
  const runs: Row[] = [];
  const pageHosts = new Set<string>();
  const violations: Row[] = [];
  const errors: Row[] = [];
  const modelBytes: Record<string, number> = {};
  const modelFiles: Record<string, string[]> = {};
  const tag = { invocation_id: INVOCATION_ID };

  for (const s of SESSIONS) {
    const name = sessionName(s);
    sessionHosts = new Set<string>();
    const quiet = await waitForQuietMachine(name);
    const page = await (await contextFor(s.isolated)).newPage();
    if (s.backend === "wasm") {
      await page.addInitScript(() => {
        delete (Navigator.prototype as unknown as { gpu?: unknown }).gpu;
      });
    }
    await page.exposeFunction("spikeLoad1", load1);
    await page.exposeFunction("spikeWaitQuiet", waitQuietBlock);
    page.on("console", (m) => console.log(`[${name}] ${m.text()}`));
    await page.goto(`${s.isolated ? "/iso" : ""}/spike/index.html`);
    await page.waitForFunction(() => "spike" in window);
    const res = await page.evaluate(
      (o) => (window as unknown as { spike: { runSession: (x: unknown) => Promise<any> } }).spike.runSession(o),
      { ...s, runs: RUNS, gates: GATES, variants: variantsFor(VARIANTS, s) },
    );
    sessions.push({
      backend: s.backend,
      isolated: s.isolated,
      ...tag,
      code_rev: CODE_REV,
      code_dirty: CODE_DIRTY,
      measured_at: new Date().toISOString(),
      model_source: MODELS,
      load1_basis: "block_start",
      gates: GATES,
      runs_per_metric: RUNS,
      load_max: LOAD_MAX,
      start_max: START_MAX,
      block_wait_max_s: BLOCK_WAIT_S,
      variants_requested: VARIANTS ?? null,
      hosts: [...new Set([...sessionHosts, ...res.hosts])].filter((h) => !h.startsWith("localhost")).sort(),
      ...quiet,
      load1_end: load1(),
      ...res.info,
    });
    for (const r of res.runs) runs.push({ ...r, ...tag, load_flag: r.load1 === null || r.load1 >= LOAD_MAX });
    for (const h of res.hosts) pageHosts.add(h);
    violations.push(...res.violations.map((v: object) => ({ ...v, ...s, ...tag })));
    errors.push(...res.errors.map((e: object) => ({ ...e, ...s, ...tag })));
    for (const [role, m] of Object.entries(res.models as Record<string, { bytes: number; files: string[] }>)) {
      modelBytes[role] = Math.max(modelBytes[role] ?? 0, m.bytes);
      modelFiles[role] = m.files;
    }
    await page.close();
  }

  const data = path.join(WEB, "spike", "data");
  const sizes: Record<string, number> = {};
  for (const [name, v] of Object.entries(JSON.parse(fs.readFileSync(path.join(data, "sizes.json"), "utf8")) as Record<string, { bytes_gzip: number }>)) {
    sizes[name] = v.bytes_gzip;
  }
  // JS each built page loads (its module script and preloads), gzip: retrieval page and answer page.
  const pageJs = (html: string) => {
    const file = path.join(WEB, "dist", "spike", html);
    const refs = [...fs.readFileSync(file, "utf8").matchAll(/(?:src|href)="([^"]+\.js)"/g)].map((m) => path.resolve(path.dirname(file), m[1]));
    return [...new Set(refs)].reduce((a, f) => a + gz(f), 0);
  };
  sizes["spike_js"] = pageJs("index.html");
  sizes["answer_js"] = pageJs("answer.html");
  for (const f of fs.readdirSync(path.join(WEB, "dist", "spike", "ort"))) sizes[`ort/${f}`] = gz(path.join(WEB, "dist", "spike", "ort", f));

  // Merge with the existing file: keep sessions not measured now; move re-measured ones to `replaced`.
  let replaced: Row[] = [];
  const invocations: Record<string, unknown>[] = [];
  let carried: Record<string, unknown> = {}; // top-level sections written by other runners
  const thisSessions = sessions.slice();
  if (!FRESH && fs.existsSync(OUT)) {
    const prev = JSON.parse(fs.readFileSync(OUT, "utf8"));
    carried = Object.fromEntries(Object.entries(prev).filter(([k]) => !OWN_KEYS.has(k)));
    const redo = (x: SessionKey) => SESSIONS.some((s) => same(s, x));
    const of = (xs: Row[] | undefined, s: SessionKey) => (xs ?? []).filter((x) => same(x, s));
    replaced = [...(prev.replaced ?? [])];
    invocations.push(...(prev.invocations ?? []));
    for (const ps of prev.sessions as Row[]) {
      if (redo(ps)) {
        replaced.push({ ...ps, replaced_by: INVOCATION_ID, runs: of(prev.runs, ps), errors: of(prev.errors, ps), csp_violations: of(prev.csp_violations, ps) });
      } else {
        sessions.unshift(ps);
        runs.unshift(...of(prev.runs, ps));
        errors.unshift(...of(prev.errors, ps));
        violations.unshift(...of(prev.csp_violations, ps));
      }
    }
    for (const h of prev.hosts_detail?.performance_observer ?? []) pageHosts.add(h);
    for (const h of prev.hosts_detail?.network_incl_redirects ?? []) networkHosts.add(h);
    failedRequests.unshift(...(prev.failed_requests ?? [])); // every failure seen, every invocation
    for (const [role, b] of Object.entries((prev.model_bytes ?? {}) as Record<string, number>)) modelBytes[role] = Math.max(modelBytes[role] ?? 0, b);
    for (const [role, f] of Object.entries((prev.model_files ?? {}) as Record<string, string[]>)) modelFiles[role] ??= f;
  }

  invocations.push({
    invocation_id: INVOCATION_ID,
    code_rev: CODE_REV,
    code_dirty: CODE_DIRTY,
    sessions: SESSIONS.map(sessionName),
    model_source: MODELS,
    ...(MODELS === "disk" ? { disk } : {}),
  });

  const backendFiles: Record<string, { wasm: string; webgpu: string; webgpu_requires: string[] }> = {};
  for (const [role, e] of Object.entries(LOCK)) {
    if (e.source === "webllm") continue;
    backendFiles[role] = { wasm: e.dtype, webgpu: e.webgpu?.dtype ?? e.dtype, webgpu_requires: e.webgpu?.requires ?? [] };
  }

  const results = {
    ...carried,
    device: deviceName(),
    os: `macOS ${execFileSync("sw_vers", ["-productVersion"]).toString().trim()}`,
    chrome: `Google Chrome ${browser.version()} (Playwright channel "chrome", headed)`,
    transformersjs: pkgVersion("@huggingface/transformers"),
    onnxruntime_web: pkgVersion("onnxruntime-web"),
    webllm: pkgVersion("@mlc-ai/web-llm"),
    date: new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()),
    method: {
      runs_per_metric: RUNS,
      warmup: 1,
      load_rule: "each session waits up to SPIKE_MAX_WAIT_MIN (its own budget) for load1 < its start_max, then starts anyway; each block waits up to its block_wait_max_s for load1 < its load_max; a row is load_flag true when its load1 >= its session's load_max. Sessions record their own start_max, load_max and block_wait_max_s.",
      load1_note:
        "sessions with load1_basis 'block_start': a row's load1 is the 1-minute load average sampled just before its block (before the warm-up) and load1_end the value when it finished (information only). Rows derived from one block (cosines, overlaps) share its load1. Sessions with load1_basis 'block_end' (measured before this rule) recorded only the end-of-block value, as load1. load1 includes the spike's own earlier CPU use.",
      launch_args: SPIKE_CHROME_ARGS,
      wasm_backend: "init script deletes Navigator.prototype.gpu; Transformers.js device 'wasm'",
      isolation: "same origin; /iso/ paths add COOP same-origin + COEP credentialless",
      model_source_note: "'disk': pinned files served from .models/ (sha256-checked) by Playwright routing; 'network': fetched from huggingface.co",
      csp: SPIKE_CSP,
    },
    sessions,
    runs,
    sizes,
    backend_files: backendFiles,
    cross_dtype: crossDtype(data),
    model_bytes: modelBytes,
    model_files: modelFiles,
    hosts: [...new Set([...pageHosts, ...networkHosts])].filter((h) => !h.startsWith("localhost")).sort(),
    hosts_detail: {
      performance_observer: [...pageHosts].sort(),
      network_incl_redirects: [...networkHosts].sort(),
    },
    csp_violations: violations,
    failed_requests: failedRequests,
    errors,
    replaced,
    invocations,
  };
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(results, null, 1) + "\n");
  console.log(`wrote ${OUT} (invocation ${INVOCATION_ID}; disk served ${disk.served} responses, ${(disk.bytes / 1e6).toFixed(1)} MB)`);

  // Pinned-file rows must all run; a failing variant (fp16/fp32 file) is recorded, not fatal.
  expect(disk.sha_mismatch).toEqual([]);
  expect(errors.filter((e) => !e.variant)).toEqual([]);
  expect(violations).toEqual([]);
  for (const s of thisSessions) expect(s.cross_origin_isolated, `cross_origin_isolated ${sessionName(s)}`).toBe(s.isolated);
  for (const s of thisSessions) {
    for (const [gate, option, metric] of REQUIRED) {
      const hit = runs.find((r) => !r.variant && r.invocation_id === INVOCATION_ID && r.gate === gate && r.option === option && r.metric === metric && same(r, s));
      expect(hit, `${gate} ${option} ${metric} ${sessionName(s)}`).toBeTruthy();
    }
  }
});
