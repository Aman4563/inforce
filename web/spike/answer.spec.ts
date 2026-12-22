/**
 * Runs the on-device answer spike (gate S4, WebGPU only) in Chrome and writes an `answers` section
 * into the results JSON (other sections are kept).
 *
 *   cd web && npx playwright test spike/answer.spec.ts --project=spike-chrome
 *
 * For each model of models.lock.json (llm_small first, then llm_main): if it is not yet in Cache
 * Storage, one page downloads and loads it cold (time, bytes per host from the browser's network
 * events, hosts); a fresh page then loads it from the cache (warm load) and answers ANSWER_N
 * questions after one uncounted warm-up. Chrome runs with a persistent profile
 * (.models/chrome-profile-webllm, gitignored), so a re-run reuses the cache and keeps the earlier
 * cold record instead of downloading again.
 *
 * Env:
 * - ANSWER_ROLES: comma list (default llm_small,llm_main).
 * - ANSWER_N: questions per model (default 10).
 * - ANSWER_ISO: "1" (default) serves the page under /iso/ (COOP same-origin + COEP credentialless),
 *   so the downloads also show the LLM hosts load under isolation; "0" serves it plain.
 * - SPIKE_START_MAX (default 4), SPIKE_MAX_WAIT_MIN (default 30): before each model's cold and warm
 *   steps the runner waits up to SPIKE_MAX_WAIT_MIN for load1 < SPIKE_START_MAX, then starts anyway;
 *   the value is recorded as load1_start.
 * - SPIKE_LOAD_MAX (default 4), SPIKE_BLOCK_WAIT_S (default 90): before the warm load and before
 *   each question the page waits up to SPIKE_BLOCK_WAIT_S for load1 < SPIKE_LOAD_MAX; each answer
 *   records load1 and load_flag.
 * - SPIKE_OUT (default ../docs/decisions/0001-browser-spike.json).
 * - ANSWER_OUTPUTS_DIR (default ../data/cache/spike-answers, gitignored): the models' full outputs
 *   go to <dir>/<invocation_id>.json. The results JSON keeps only each output's sha256 and length,
 *   since outputs quote (and sometimes alter) RBI text, which must not be published altered.
 */
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { type BrowserContext, chromium, expect, test } from "@playwright/test";
import { SPIKE_CHROME_ARGS } from "../playwright.config";
import { SPIKE_CSP } from "../vite.config";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO = path.resolve(WEB, "..");
const LOCK = JSON.parse(fs.readFileSync(path.join(REPO, "models.lock.json"), "utf8")) as Record<string, Record<string, unknown>>;
const PROFILE = path.join(REPO, ".models", "chrome-profile-webllm");
const OUTPUTS_DIR = process.env.ANSWER_OUTPUTS_DIR ?? path.join(REPO, "data", "cache", "spike-answers");
const OUT = path.resolve(WEB, process.env.SPIKE_OUT ?? "../docs/decisions/0001-browser-spike.json");
const ROLES = (process.env.ANSWER_ROLES ?? "llm_small,llm_main").split(",").map((r) => r.trim());
const N = Number(process.env.ANSWER_N ?? 10);
const ISO = (process.env.ANSWER_ISO ?? "1") === "1";
const LOAD_MAX = Number(process.env.SPIKE_LOAD_MAX ?? 4);
const BLOCK_WAIT_S = Number(process.env.SPIKE_BLOCK_WAIT_S ?? 90);
const START_MAX = Number(process.env.SPIKE_START_MAX ?? 4);
const MAX_WAIT_MIN = Number(process.env.SPIKE_MAX_WAIT_MIN ?? 30);
for (const r of ROLES) if (LOCK[r]?.source !== "webllm") throw new Error(`ANSWER_ROLES: ${r} is not a WebLLM role in models.lock.json`);

const INVOCATION_ID = `${new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z")}-${crypto.randomBytes(2).toString("hex")}`;
const git = (...args: string[]) => execFileSync("git", args, { cwd: REPO }).toString().trim();
const CODE_REV = git("rev-parse", "HEAD");
const CODE_DIRTY = git("status", "--porcelain", "--untracked-files=normal", "--", "web", "spike", "models.lock.json") !== "";

const load1 = () => Math.round(os.loadavg()[0] * 100) / 100;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
/** Before a step: waits up to MAX_WAIT_MIN for load1 < START_MAX, then starts anyway. */
async function waitQuietStart(what: string): Promise<{ load1_start: number; waited_min: number }> {
  const t0 = Date.now();
  while (load1() >= START_MAX && Date.now() - t0 < MAX_WAIT_MIN * 60_000) {
    console.log(`[answer] ${what}: load1 ${load1()} >= ${START_MAX}; waiting (${((Date.now() - t0) / 60_000).toFixed(1)} min)`);
    await sleep(30_000);
  }
  console.log(`[answer] ${what}: starting at load1 ${load1()}`);
  return { load1_start: load1(), waited_min: Math.round((Date.now() - t0) / 6_000) / 10 };
}

async function waitQuietBlock(): Promise<{ load1: number; waited_s: number }> {
  const t0 = Date.now();
  while (load1() >= LOAD_MAX && Date.now() - t0 < BLOCK_WAIT_S * 1000) await sleep(5_000);
  return { load1: load1(), waited_s: Math.round((Date.now() - t0) / 100) / 10 };
}

/** A persistent context has no Browser object, so read the version from the Chrome binary. */
const CHROME_MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"; // channel "chrome" on macOS
function chromeVersion(): string {
  try {
    return execFileSync(CHROME_MAC, ["--version"]).toString().trim();
  } catch {
    return "Google Chrome (version unknown)";
  }
}

type Phase = { name: string; bytes: number; requests: number; byHost: Record<string, number>; hosts: Set<string>; failed: { url: string; status: number }[] };
const newPhase = (name: string): Phase => ({ name, bytes: 0, requests: 0, byHost: {}, hosts: new Set(), failed: [] });

function readResults(): Record<string, any> {
  return fs.existsSync(OUT) ? JSON.parse(fs.readFileSync(OUT, "utf8")) : {};
}
function writeAnswers(answers: Record<string, unknown>): void {
  const all = readResults(); // re-read: keep every other section as it is on disk now
  all.answers = answers;
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(all, null, 1) + "\n");
}
/** Full outputs, kept out of the results JSON (written to OUTPUTS_DIR). */
const outputs: Record<string, { warmup: { id: string; output: string } | null; questions: { id: string; output: string }[] }> = {};
/** A row without its output text: the output's sha256 (UTF-8) and length (code points) instead. */
function withoutOutput(row: Record<string, any>): Record<string, any> {
  const { output, ...rest } = row as { output?: string };
  return {
    ...rest,
    output_sha256: output === undefined ? null : crypto.createHash("sha256").update(output, "utf8").digest("hex"),
    output_len: output === undefined ? null : [...output].length,
  };
}
function writeOutputs(): void {
  fs.mkdirSync(OUTPUTS_DIR, { recursive: true });
  fs.writeFileSync(path.join(OUTPUTS_DIR, `${INVOCATION_ID}.json`), JSON.stringify({ invocation_id: INVOCATION_ID, models: outputs }, null, 1) + "\n");
}
const p50 = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  return s.length ? (s[Math.floor((s.length - 1) / 2)] + s[Math.ceil((s.length - 1) / 2)]) / 2 : null;
};
const p95 = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  if (!s.length) return null;
  const pos = (s.length - 1) * 0.95;
  return s[Math.floor(pos)] + (s[Math.ceil(pos)] - s[Math.floor(pos)]) * (pos - Math.floor(pos));
};

test("on-device answer models on WebGPU", async () => {
  test.setTimeout(3 * 60 * 60 * 1000);
  fs.mkdirSync(PROFILE, { recursive: true });
  const context: BrowserContext = await chromium.launchPersistentContext(PROFILE, {
    channel: "chrome",
    headless: false,
    viewport: { width: 1000, height: 700 },
    args: SPIKE_CHROME_ARGS,
    baseURL: "http://localhost:4173",
  });
  let phase = newPhase("setup");
  context.on("requestfinished", async (req) => {
    const ph = phase;
    const host = new URL(req.url()).host;
    if (host.startsWith("localhost")) return;
    ph.hosts.add(host);
    ph.requests++;
    try {
      const n = (await req.sizes()).responseBodySize;
      ph.bytes += n;
      ph.byHost[host] = (ph.byHost[host] ?? 0) + n;
    } catch {
      /* size unavailable */
    }
  });
  context.on("request", (req) => {
    const host = new URL(req.url()).host;
    if (!host.startsWith("localhost")) phase.hosts.add(host); // redirect hops included
  });
  context.on("response", (r) => {
    if (r.status() >= 400) phase.failed.push({ url: r.url(), status: r.status() });
  });

  const prev = readResults().answers ?? {};
  const answers: Record<string, any> = {
    ...prev,
    backend: "webgpu",
    webllm: JSON.parse(fs.readFileSync(path.join(WEB, "node_modules", "@mlc-ai", "web-llm", "package.json"), "utf8")).version,
    chrome: `${chromeVersion()} (Playwright channel "chrome", headed, persistent profile)`,
    isolated: ISO,
    csp: SPIKE_CSP,
    method: {
      questions: `the first ${N} spike queries, each with its top-6 spike chunks by the Python cross-encoder score (py_rerank.json); one uncounted warm-up question (the first) before the ${N} timed ones`,
      first_token: "wall clock in the page from the request to the first streamed content delta (webllm_ttft_s is WebLLM's prefill time)",
      total: "wall clock in the page from the request to the end of the stream",
      bytes: "response body bytes of every non-localhost request during the cold step, from Playwright's network events",
      load_rule: `before the warm load and each question the page waits up to ${BLOCK_WAIT_S} s for load1 < ${LOAD_MAX}; load_flag when load1 >= ${LOAD_MAX}`,
      statistic: "S4 (the on-device answers gate) is judged on the p50 of the timed questions",
      quotes:
        "diagnostics for the answer verifier, not G1 criteria; cited chunk ids are looked up without their square brackets. quotes_verbatim: the quote is an exact substring of the chunk its claim cites; quotes_verbatim_any: of any of the question's 6 chunks; quotes_loose: of any of them after NFKC, plain quotes and dashes and collapsed whitespace on both sides (the rest were altered)",
      outputs: "each output is replaced by output_sha256 (SHA-256 of its UTF-8 bytes) and output_len (Unicode code points); the full outputs are kept outside the repo",
    },
    models: { ...(prev.models ?? {}) },
  };
  const invocations: Record<string, unknown>[] = [...(prev.invocations ?? [])];

  const open = async () => {
    const page = await context.newPage();
    await page.exposeFunction("spikeWaitQuiet", waitQuietBlock);
    page.on("console", (m) => console.log(`[answer] ${m.text()}`));
    await page.goto(`${ISO ? "/iso" : ""}/spike/answer.html`);
    await page.waitForFunction(() => "answerSpike" in window);
    return page;
  };
  const call = <T>(page: Awaited<ReturnType<typeof open>>, fn: string, ...args: unknown[]) =>
    page.evaluate(([f, a]) => (window as any).answerSpike[f as string](...(a as unknown[])), [fn, args] as const) as Promise<T>;

  for (const role of ROLES) {
    const e = LOCK[role];
    const rec: Record<string, any> = { ...(answers.models[role] ?? {}), model_id: e.model_id, size_bytes_lock: e.size_bytes };

    // Cold step: only when the model is not in this profile's Cache Storage.
    let page = await open();
    const env = await call<Record<string, unknown>>(page, "adapter");
    expect(env.webgpu, "WebGPU adapter").toBe(true);
    expect(env.cross_origin_isolated).toBe(ISO);
    answers.environment = env;
    answers.prompt = await call(page, "config");
    answers.questions = await call(page, "prompt", N);
    if (!(await call<boolean>(page, "cached", role))) {
      const quiet = await waitQuietStart(`cold ${role}`);
      phase = newPhase(`cold:${role}`);
      const l1 = load1();
      const t0 = Date.now();
      const r = await call<Record<string, any>>(page, "cold", role);
      rec.cold = {
        ...r,
        wall_ms: Date.now() - t0,
        bytes: phase.bytes,
        requests: phase.requests,
        bytes_by_host: phase.byHost,
        hosts: [...phase.hosts].sort(),
        failed_requests: phase.failed,
        isolated: ISO,
        load1: l1,
        ...quiet,
        invocation_id: INVOCATION_ID,
        measured_at: new Date().toISOString(),
        code_rev: CODE_REV,
        code_dirty: CODE_DIRTY,
        progress: (await call<unknown[]>(page, "progress")).filter((_, i, a) => i % 25 === 0 || i === a.length - 1),
      };
      console.log(`[answer] cold ${role}: ok ${r.ok}, ${(phase.bytes / 1e6).toFixed(1)} MB, ${((Date.now() - t0) / 1000).toFixed(1)} s, hosts ${[...phase.hosts].join(" ")}`);
      answers.models[role] = rec;
      writeAnswers(answers); // keep the one-time cold record even if a later step fails
    } else if (!rec.cold) {
      rec.cold = { ok: true, note: "already in this profile's cache before this run; no cold record", isolated: ISO };
    }
    await page.close();

    // Warm step: a fresh page and engine, loading from the cache.
    if (rec.cold?.ok) {
      const quiet = await waitQuietStart(`warm ${role}`);
      page = await open();
      phase = newPhase(`warm:${role}`);
      const w = await call<Record<string, any>>(page, "warm", role, N);
      outputs[role] = {
        warmup: w.warmup ? { id: w.warmup.id, output: w.warmup.output } : null,
        questions: (w.questions as Record<string, any>[]).map((q) => ({ id: q.id, output: q.output })),
      };
      writeOutputs();
      const qs: Record<string, any>[] = (w.questions as Record<string, any>[]).map((q) => withoutOutput({ ...q, load_flag: q.load1 === null || q.load1 >= LOAD_MAX }));
      rec.warm = {
        ok: w.ok, ms: w.ms, load1: w.load1, error: w.error, error_kind: w.error_kind,
        network_bytes: phase.bytes, hosts: [...phase.hosts].sort(), invocation_id: INVOCATION_ID,
        measured_at: new Date().toISOString(), code_rev: CODE_REV, code_dirty: CODE_DIRTY, load_max: LOAD_MAX,
        start_max: START_MAX, ...quiet,
      };
      rec.warmup = w.warmup ? withoutOutput(w.warmup) : null;
      rec.questions = qs;
      const first = qs.map((q) => q.first_token_ms).filter((x) => x !== null);
      const total = qs.map((q) => q.total_ms);
      rec.summary = {
        n: qs.length,
        first_token_ms: { p50: p50(first), p95: p95(first) },
        total_ms: { p50: p50(total), p95: p95(total) },
        prompt_tokens_max: Math.max(...qs.map((q) => q.prompt_tokens ?? 0)),
        completion_tokens_max: Math.max(...qs.map((q) => q.completion_tokens ?? 0)),
        json_valid: qs.filter((q) => q.json_valid).length,
        schema_valid: qs.filter((q) => q.schema_valid).length,
        finish_length: qs.filter((q) => q.finish_reason === "length").length,
        load_flagged: qs.filter((q) => q.load_flag).length,
        claims: qs.reduce((a, q) => a + (q.claims ?? 0), 0),
        quotes_verbatim: qs.reduce((a, q) => a + (q.quotes_verbatim ?? 0), 0),
        quotes_verbatim_any: qs.reduce((a, q) => a + (q.quotes_verbatim_any ?? 0), 0),
        quotes_loose: qs.reduce((a, q) => a + (q.quotes_loose ?? 0), 0),
        chunk_ids_known: qs.filter((q) => q.chunk_ids_known === true).length,
      };
      answers.csp_violations = w.violations;
      await page.close();
    } else {
      rec.warm = { ok: false, error: "cold load failed", invocation_id: INVOCATION_ID };
      rec.questions = [];
    }
    answers.models[role] = rec;
    writeAnswers(answers);
  }

  invocations.push({ invocation_id: INVOCATION_ID, roles: ROLES, n: N, isolated: ISO, code_rev: CODE_REV, code_dirty: CODE_DIRTY, load_max: LOAD_MAX });
  answers.invocations = invocations;
  answers.hosts = [...new Set(Object.values(answers.models as Record<string, any>).flatMap((m) => [...(m.cold?.hosts ?? []), ...(m.warm?.hosts ?? [])]))].sort();
  writeAnswers(answers);
  await context.close();
  console.log(`wrote answers to ${OUT} (invocation ${INVOCATION_ID})`);
  expect(answers.csp_violations ?? []).toEqual([]);
});
