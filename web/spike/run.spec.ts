/**
 * Runs the retrieval spike (G1 S1–S3) in Chrome on WebGPU and on WASM (navigator.gpu removed),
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
 * - SPIKE_LOAD_MAX (default 4), SPIKE_MAX_WAIT_MIN (default 30): each session first waits, up to
 *   its own SPIKE_MAX_WAIT_MIN budget, for the 1-minute load average to drop below SPIKE_LOAD_MAX,
 *   then starts anyway. Every row's load1 is sampled just before its block; the row gets
 *   load_flag true when that value is at or above SPIKE_LOAD_MAX. load1_end is information only.
 * - SPIKE_OUT (default ../docs/decisions/0001-browser-spike.json). An existing file is merged:
 *   sessions not measured now are kept, and a session measured again moves, with its rows, to
 *   `replaced` instead of being overwritten. SPIKE_FRESH=1 starts a new file.
 * - SPIKE_GATES: comma list of S1, S2, S3 (default all), for quick checks.
 *
 * Every session records invocation_id and code_rev (git HEAD; code_dirty if tracked files differ).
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
const MAX_WAIT_MIN = Number(process.env.SPIKE_MAX_WAIT_MIN ?? 30);
const FRESH = process.env.SPIKE_FRESH === "1";
const SESSIONS = parseSessions(process.env.SPIKE_SESSIONS ?? "webgpu,wasm,webgpu-iso,wasm-iso");
const VARIANTS = process.env.SPIKE_VARIANTS;
const MODELS = process.env.SPIKE_MODELS ?? "disk";
if (MODELS !== "disk" && MODELS !== "network") throw new Error(`SPIKE_MODELS: use disk or network, not "${MODELS}"`);
const GATES = (process.env.SPIKE_GATES ?? "S1,S2,S3").split(",").map((g) => g.trim());

const INVOCATION_ID = `${new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z")}-${crypto.randomBytes(2).toString("hex")}`;
const git = (...args: string[]) => execFileSync("git", args, { cwd: REPO }).toString().trim();
const CODE_REV = git("rev-parse", "HEAD");
const CODE_DIRTY = git("status", "--porcelain", "--untracked-files=no") !== "";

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

/** Waits up to this session's own budget for load1 < LOAD_MAX. */
async function waitForQuietMachine(name: string): Promise<{ load1_start: number; waited_min: number; load_flag: boolean }> {
  const t0 = Date.now();
  while (load1() >= LOAD_MAX && Date.now() - t0 < MAX_WAIT_MIN * 60_000) {
    console.log(`[${name}] load1 ${load1()} >= ${LOAD_MAX}; waiting (${((Date.now() - t0) / 60_000).toFixed(1)} min)`);
    await sleep(30_000);
  }
  const l = load1();
  return { load1_start: l, waited_min: Math.round((Date.now() - t0) / 6_000) / 10, load_flag: l >= LOAD_MAX };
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

test("retrieval models on WebGPU and WASM, plain and isolated", async ({ browser }) => {
  if (MODELS === "disk") {
    checkModelsOnDisk(LOCK, MODELS_DIR, SESSIONS.some((s) => variantsFor(VARIANTS, s) ?? (s.backend === "webgpu" && !s.isolated)));
  }
  const disk: DiskStats = { served: 0, bytes: 0, not_in_lock: [], sha_mismatch: [], unpinned_probes: [] };
  const networkHosts = new Set<string>(); // includes redirect hops, which resource timing hides
  const failedRequests: Record<string, unknown>[] = []; // per context (plain or isolated)
  const contexts = new Map<boolean, Awaited<ReturnType<typeof browser.newContext>>>();
  const contextFor = async (isolated: boolean) => {
    if (!contexts.has(isolated)) {
      const c = await browser.newContext();
      if (MODELS === "disk") await serveModelsFromDisk(c, LOCK, MODELS_DIR, disk);
      c.on("request", (r) => networkHosts.add(new URL(r.url()).host));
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
    const quiet = await waitForQuietMachine(name);
    const page = await (await contextFor(s.isolated)).newPage();
    if (s.backend === "wasm") {
      await page.addInitScript(() => {
        delete (Navigator.prototype as unknown as { gpu?: unknown }).gpu;
      });
    }
    await page.exposeFunction("spikeLoad1", load1);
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
  const assets = path.join(WEB, "dist", "assets");
  sizes["spike_js"] = fs.readdirSync(assets).filter((f) => f.endsWith(".js")).reduce((a, f) => a + gz(path.join(assets, f)), 0);
  for (const f of fs.readdirSync(path.join(WEB, "dist", "spike", "ort"))) sizes[`ort/${f}`] = gz(path.join(WEB, "dist", "spike", "ort", f));

  // Merge with the existing file: keep sessions not measured now; move re-measured ones to `replaced`.
  let replaced: Row[] = [];
  const invocations: Record<string, unknown>[] = [];
  if (!FRESH && fs.existsSync(OUT)) {
    const prev = JSON.parse(fs.readFileSync(OUT, "utf8"));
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

  const results = {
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
      load_rule: `each session waits up to ${MAX_WAIT_MIN} min (its own budget) for load1 < ${LOAD_MAX}, then starts anyway; a row is load_flag true when its load1 >= ${LOAD_MAX}`,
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
  for (const s of sessions) expect(s.cross_origin_isolated, `cross_origin_isolated ${sessionName(s)}`).toBe(s.isolated);
  for (const s of sessions) {
    for (const [gate, option, metric] of REQUIRED) {
      const hit = runs.find((r) => !r.variant && r.gate === gate && r.option === option && r.metric === metric && same(r, s));
      expect(hit, `${gate} ${option} ${metric} ${sessionName(s)}`).toBeTruthy();
    }
  }
});
