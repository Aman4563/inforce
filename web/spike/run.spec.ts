/**
 * Runs the retrieval spike (G1 S1–S3) in Chrome on WebGPU and on WASM (navigator.gpu removed),
 * each served plain and with COOP same-origin + COEP credentialless, and writes the results JSON.
 *
 *   cd web && npx playwright test spike/run.spec.ts --project=spike-chrome
 *
 * Env: SPIKE_RUNS (default 30), SPIKE_OUT (default ../docs/decisions/0001-browser-spike.json),
 * SPIKE_SESSIONS (default "webgpu,wasm,webgpu+iso,wasm+iso"), SPIKE_LOAD_MAX (default 4),
 * SPIKE_MAX_WAIT_MIN (default 30): before each session, wait until the 1-minute load average is
 * below SPIKE_LOAD_MAX. The waiting budget is shared by the whole run; once it is spent, sessions
 * start at once. A run row whose own load1 is at or above SPIKE_LOAD_MAX gets load_flag true.
 *
 * SPIKE_MERGE=1 re-measures only SPIKE_SESSIONS and keeps the other sessions' rows already in
 * SPIKE_OUT (each session records when it was measured).
 *
 * Plain and isolated sessions use separate browser contexts, so the isolated sessions download
 * the models again under COEP credentialless (the "every model host still loads" check).
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { expect, test } from "@playwright/test";
import { SPIKE_CHROME_ARGS } from "../playwright.config";
import { SPIKE_CSP } from "../vite.config";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RUNS = Number(process.env.SPIKE_RUNS ?? 30);
const OUT = path.resolve(WEB, process.env.SPIKE_OUT ?? "../docs/decisions/0001-browser-spike.json");
const LOAD_MAX = Number(process.env.SPIKE_LOAD_MAX ?? 4);
const MAX_WAIT_MIN = Number(process.env.SPIKE_MAX_WAIT_MIN ?? 30);
const MERGE = process.env.SPIKE_MERGE === "1";
const SESSIONS = (process.env.SPIKE_SESSIONS ?? "webgpu,wasm,webgpu+iso,wasm+iso").split(",").map((s) => ({
  backend: s.split("+")[0] as "webgpu" | "wasm",
  isolated: s.endsWith("+iso"),
}));

const REQUIRED: [string, string, string][] = [
  ["S1", "E1", "query_embed_ms"], ["S1", "E1", "chunk_cosine_python"], ["S1", "E1", "retrieval_fusion_ms"],
  ["S1", "E2", "query_embed_ms"], ["S1", "E2", "chunk_cosine_python"], ["S1", "E2", "retrieval_fusion_ms"],
  ["S2", "R30", "pairs_ms"], ["S2", "R30", "top8_overlap_python"],
  ["S2", "R20", "pairs_ms"], ["S2", "R20", "top8_overlap_python"],
  ["S3", "model", "query_token_cosine_pylate"],
  ["S3", "LI1", "encode_maxsim50_ms"], ["S3", "LI1", "top10_overlap_1bit_vs_fp32"],
  ["S3", "LI2", "encode30_maxsim_ms"],
];

const load1 = () => Math.round(os.loadavg()[0] * 100) / 100;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

let waitBudgetMs = MAX_WAIT_MIN * 60_000;
async function waitForQuietMachine(): Promise<{ load1_start: number; waited_min: number; load_flag: boolean }> {
  const t0 = Date.now();
  while (load1() >= LOAD_MAX && Date.now() - t0 < waitBudgetMs) {
    console.log(`load1 ${load1()} >= ${LOAD_MAX}; waiting (${((Date.now() - t0) / 60_000).toFixed(1)} min)`);
    await sleep(30_000);
  }
  waitBudgetMs = Math.max(0, waitBudgetMs - (Date.now() - t0));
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

test("retrieval models on WebGPU and WASM, plain and isolated", async ({ browser }) => {
  const networkHosts = new Set<string>(); // includes redirect hops, which resource timing hides
  const failedRequests: { url: string; status: number; isolated: boolean }[] = [];
  const contexts = new Map<boolean, Awaited<ReturnType<typeof browser.newContext>>>();
  const contextFor = async (isolated: boolean) => {
    if (!contexts.has(isolated)) {
      const c = await browser.newContext();
      c.on("request", (r) => networkHosts.add(new URL(r.url()).host));
      c.on("response", (r) => {
        if (r.status() >= 400) failedRequests.push({ url: r.url(), status: r.status(), isolated });
      });
      contexts.set(isolated, c);
    }
    return contexts.get(isolated)!;
  };

  const sessions: Record<string, unknown>[] = [];
  const runs: Record<string, unknown>[] = [];
  const pageHosts = new Set<string>();
  const violations: unknown[] = [];
  const errors: unknown[] = [];
  const modelBytes: Record<string, number> = {};
  const modelFiles: Record<string, string[]> = {};

  for (const s of SESSIONS) {
    const quiet = await waitForQuietMachine();
    const page = await (await contextFor(s.isolated)).newPage();
    if (s.backend === "wasm") {
      await page.addInitScript(() => {
        delete (Navigator.prototype as unknown as { gpu?: unknown }).gpu;
      });
    }
    await page.exposeFunction("spikeLoad1", load1);
    page.on("console", (m) => console.log(`[${s.backend}${s.isolated ? "+iso" : ""}] ${m.text()}`));
    await page.goto(`${s.isolated ? "/iso" : ""}/spike/index.html`);
    await page.waitForFunction(() => "spike" in window);
    const res = await page.evaluate(
      (o) => (window as unknown as { spike: { runSession: (x: unknown) => Promise<any> } }).spike.runSession(o),
      { ...s, runs: RUNS },
    );
    sessions.push({ backend: s.backend, isolated: s.isolated, measured_at: new Date().toISOString(), ...quiet, load1_end: load1(), ...res.info });
    for (const r of res.runs) runs.push({ ...r, load_flag: r.load1 === null || r.load1 >= LOAD_MAX });
    for (const h of res.hosts) pageHosts.add(h);
    violations.push(...res.violations.map((v: object) => ({ ...v, backend: s.backend, isolated: s.isolated })));
    errors.push(...res.errors.map((e: object) => ({ ...e, backend: s.backend, isolated: s.isolated })));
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

  if (MERGE && fs.existsSync(OUT)) {
    // Keep the rows of sessions not re-measured in this invocation.
    const prev = JSON.parse(fs.readFileSync(OUT, "utf8"));
    const redo = (x: { backend: string; isolated: boolean }) => SESSIONS.some((s) => s.backend === x.backend && s.isolated === x.isolated);
    const keep = <T extends { backend: string; isolated: boolean }>(xs: T[]) => xs.filter((x) => !redo(x));
    sessions.unshift(...keep(prev.sessions));
    runs.unshift(...keep(prev.runs));
    errors.unshift(...keep(prev.errors));
    violations.unshift(...keep(prev.csp_violations));
    for (const h of prev.hosts_detail.performance_observer) pageHosts.add(h);
    for (const h of prev.hosts_detail.network_incl_redirects) networkHosts.add(h);
    failedRequests.unshift(...prev.failed_requests); // every failure seen, from both invocations
    for (const [role, b] of Object.entries(prev.model_bytes as Record<string, number>)) modelBytes[role] = Math.max(modelBytes[role] ?? 0, b);
    for (const [role, f] of Object.entries(prev.model_files as Record<string, string[]>)) modelFiles[role] ??= f;
  }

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
      load_rule: `each session starts once load1 < ${LOAD_MAX}, waiting at most ${MAX_WAIT_MIN} min in total over the run; a row is load_flag true when its own load1 >= ${LOAD_MAX}`,
      load1_note: "load1 is the 1-minute load average when the block finished; it includes the spike's own CPU use",
      launch_args: SPIKE_CHROME_ARGS,
      wasm_backend: "init script deletes Navigator.prototype.gpu; Transformers.js device 'wasm'",
      isolation: "same origin; /iso/ paths add COOP same-origin + COEP credentialless",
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
  };
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(results, null, 1) + "\n");
  console.log(`wrote ${OUT}`);

  // Pinned-file rows must all run; a failing WebGPU variant (fp16/fp32 file) is recorded, not fatal.
  expect(errors.filter((e) => !(e as { variant?: boolean }).variant)).toEqual([]);
  expect(violations).toEqual([]);
  for (const s of sessions) expect(s.crossOriginIsolated, `crossOriginIsolated ${s.backend}`).toBe(s.isolated);
  for (const s of sessions as { backend: string; isolated: boolean }[]) {
    for (const [gate, option, metric] of REQUIRED) {
      const hit = runs.find((r) => !r.variant && r.gate === gate && r.option === option && r.metric === metric && r.backend === s.backend && r.isolated === s.isolated);
      expect(hit, `${gate} ${option} ${metric} ${s.backend} isolated=${s.isolated}`).toBeTruthy();
    }
  }
});
