/**
 * Browser spike, part 1: retrieval models in the browser. Gate G1 is the spike's decision; this
 * part measures S1 (embedder), S2 (reranker) and S3 (late interaction).
 *
 * Every model comes from models.lock.json (repo, revision, dtype, ONNX file). Spike inputs come
 * from web/spike/data (written by spike/prepare.py). `window.spike.runSession()` measures one
 * backend in one isolation mode and returns raw numbers; nothing is decided here.
 */
import {
  AutoModel,
  AutoModelForSequenceClassification,
  AutoTokenizer,
  Tensor,
  env,
} from "@huggingface/transformers";
import lockJson from "../../models.lock.json";

type LockEntry = {
  repo: string;
  revision: string;
  files: Record<string, string>;
  dtype: string;
  license: string;
  onnx: string;
  query_prefix?: string;
  document_prefix?: string;
  query_length?: number;
  document_length?: number;
  /** Per-backend file (fp16) loaded on WebGPU when the adapter has shader-f16. */
  webgpu?: { dtype: string; onnx: string; sha256: string; requires: string[] };
  variants?: Record<string, { onnx: string; sha256: string }>;
};
const lock = lockJson as unknown as Record<string, LockEntry>;

export type Backend = "webgpu" | "wasm";
export interface Run {
  gate: string;
  option: string;
  backend: Backend;
  isolated: boolean;
  metric: string;
  p50: number;
  p95: number;
  mean: number;
  n: number;
  unit: string;
  /** 1-minute load average sampled just before the block started (before its warm-up). */
  load1: number | null;
  /** 1-minute load average when the block finished (information only). */
  load1_end: number | null;
  /** Seconds this block waited for load1 < SPIKE_LOAD_MAX before it started. */
  block_wait_s?: number | null;
  dtype?: string;
  /** Which lock file the row measured: the role's pinned file, its WebGPU file, or a variant. */
  file?: "pinned" | "webgpu" | "variant";
  /** True for any file other than the role's pinned file (the WebGPU file included). */
  variant: boolean;
  cache?: "cold" | "warm";
  load_attempts?: number;
}
export interface SessionOptions {
  backend: Backend;
  isolated: boolean;
  runs?: number;
  gates?: string[];
  variants?: boolean;
}

const BASE = new URL("./", location.href);
const RUNS_DEFAULT = 30;

// Runtime and cache setup: the onnxruntime-web module and binary are same-origin files, as the
// CSP requires.
// useWasmCache=false keeps the module a same-origin URL; Transformers.js would otherwise turn it
// into a blob: URL, which `script-src 'self'` blocks.
env.allowLocalModels = false;
env.useBrowserCache = true;
env.useWasmCache = false;
env.backends.onnx.wasm!.wasmPaths = {
  mjs: new URL("ort/ort-wasm-simd-threaded.asyncify.mjs", BASE).href,
  wasm: new URL("ort/ort-wasm-simd-threaded.asyncify.wasm", BASE).href,
};

// --- observers ------------------------------------------------------------------------------

const hosts = new Set<string>();
performance.setResourceTimingBufferSize(100_000);
new PerformanceObserver((list) => {
  for (const e of list.getEntries()) {
    try {
      hosts.add(new URL(e.name).host);
    } catch {
      /* not a URL */
    }
  }
}).observe({ type: "resource", buffered: true });

const violations: { directive: string; blocked: string; source: string }[] = [];
document.addEventListener("securitypolicyviolation", (e) => {
  violations.push({ directive: e.violatedDirective, blocked: e.blockedURI, source: e.sourceFile });
});

function log(msg: string): void {
  console.log(msg);
  const el = document.getElementById("log");
  if (el) el.textContent += msg + "\n";
}

async function load1(): Promise<number | null> {
  const f = (window as unknown as { spikeLoad1?: () => Promise<number> }).spikeLoad1;
  return f ? Math.round((await f()) * 100) / 100 : null;
}

// Load average at the start of the current measurement block. Every row records it as `load1`
// (the runner flags on it); rows derived from the same block (cosines, overlaps) share it.
// Before each block the runner waits (up to its per-block budget) for load1 < SPIKE_LOAD_MAX.
let blockLoad1: number | null = null;
let blockWait: number | null = null;
async function beginBlock(): Promise<void> {
  const wait = (window as unknown as { spikeWaitQuiet?: () => Promise<{ load1: number; waited_s: number }> }).spikeWaitQuiet;
  if (wait) {
    const w = await wait();
    blockLoad1 = Math.round(w.load1 * 100) / 100;
    blockWait = w.waited_s;
  } else {
    blockLoad1 = await load1();
    blockWait = null;
  }
}

// --- stats ----------------------------------------------------------------------------------

function quantile(sorted: number[], q: number): number {
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

function summarise(values: number[]): { p50: number; p95: number; mean: number; n: number } {
  const s = [...values].sort((a, b) => a - b);
  const r = (x: number) => Math.round(x * 10000) / 10000;
  return {
    p50: r(quantile(s, 0.5)),
    p95: r(quantile(s, 0.95)),
    mean: r(s.reduce((a, b) => a + b, 0) / s.length),
    n: s.length,
  };
}

/** Starts a block, then one warm-up call (not recorded) and `n` timed calls, call i using item i. */
async function timed(n: number, fn: (i: number) => Promise<unknown>): Promise<number[]> {
  await beginBlock();
  await fn(0);
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    const t0 = performance.now();
    await fn(i);
    out.push(performance.now() - t0);
  }
  return out;
}

// --- data -----------------------------------------------------------------------------------

async function getJSON<T>(name: string): Promise<T> {
  const r = await fetch(new URL(`data/${name}`, BASE));
  if (!r.ok) throw new Error(`data/${name}: HTTP ${r.status}`);
  return (await r.json()) as T;
}
async function getBin(name: string): Promise<ArrayBuffer> {
  const r = await fetch(new URL(`data/${name}`, BASE));
  if (!r.ok) throw new Error(`data/${name}: HTTP ${r.status}`);
  return r.arrayBuffer();
}

type Chunk = { id: string; doc_id: string; text: string; tokens: number };
type Query = { id: string; text: string; doc_id: string };
type PyDense = { chunk_index: number[] } & Record<string, { chunks: number[][]; queries: number[][] }>;
type PyRerank = { queries: ({ candidates: number[]; scores: number[]; scores20: number[] } & Record<string, number[]>)[] };
type PyColbertTop = {
  queries: { candidates: number[]; top10: number[]; top10_first30: number[] }[];
};
type PyColbert = {
  query_prefix_id: number;
  document_prefix_id: number;
  pad_id: number;
  skiplist_ids: number[];
  query_length: number;
  document_length: number;
  do_lower_case: boolean;
  queries: { input_ids: number[]; vectors: number[][] }[];
};

// --- BM25, dense int8, RRF (the bm25.bin / dense.bin layouts the app will use) --------------

export function bm25Tokenize(text: string): string[] {
  return text.toLowerCase().match(/[\p{L}\p{N}_]{2,}/gu) ?? [];
}

function topK(scores: Float32Array, k: number): number[] {
  const idx = Array.from({ length: scores.length }, (_, i) => i);
  idx.sort((a, b) => scores[b] - scores[a] || a - b);
  return idx.slice(0, k);
}

class Bm25 {
  offsets: Uint32Array;
  docIds: Uint32Array;
  scores: Float32Array;
  vocab: Map<string, number>;
  constructor(buf: ArrayBuffer, vocab: string[], readonly nDocs: number) {
    const dv = new DataView(buf);
    const nTerms = dv.getUint32(0, true);
    const nPost = dv.getUint32(4, true);
    this.offsets = new Uint32Array(buf, 8, nTerms + 1);
    this.docIds = new Uint32Array(buf, 8 + 4 * (nTerms + 1), nPost);
    this.scores = new Float32Array(buf, 8 + 4 * (nTerms + 1) + 4 * nPost, nPost);
    this.vocab = new Map(vocab.map((w, i) => [w, i]));
  }
  search(query: string, k: number): number[] {
    const acc = new Float32Array(this.nDocs);
    for (const w of [...new Set(bm25Tokenize(query))].sort()) {
      const t = this.vocab.get(w);
      if (t === undefined) continue;
      for (let p = this.offsets[t]; p < this.offsets[t + 1]; p++) acc[this.docIds[p]] += this.scores[p];
    }
    return topK(acc, k);
  }
}

class Dense {
  n: number;
  dim: number;
  codes: Int8Array;
  scales: Float32Array;
  constructor(buf: ArrayBuffer) {
    const dv = new DataView(buf);
    this.n = dv.getUint32(0, true);
    this.dim = dv.getUint32(4, true);
    const codeBytes = this.n * this.dim;
    this.codes = new Int8Array(buf, 8, codeBytes);
    const pad = (4 - (codeBytes % 4)) % 4;
    this.scales = new Float32Array(buf, 8 + codeBytes + pad, this.n);
  }
  search(q: Float32Array, k: number): number[] {
    const { n, dim, codes, scales } = this;
    const s = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      let acc = 0;
      const base = i * dim;
      for (let j = 0; j < dim; j++) acc += q[j] * codes[base + j];
      s[i] = acc * scales[i];
    }
    return topK(s, k);
  }
}

function rrf(lists: number[][], k = 60, top = 50): number[] {
  const acc = new Map<number, number>();
  for (const list of lists) list.forEach((d, r) => acc.set(d, (acc.get(d) ?? 0) + 1 / (k + r + 1)));
  return [...acc.entries()]
    .sort((a, b) => b[1] - a[1] || a[0] - b[0])
    .slice(0, top)
    .map(([d]) => d);
}

// --- vectors --------------------------------------------------------------------------------

function normalize(v: Float32Array): Float32Array {
  let s = 0;
  for (let i = 0; i < v.length; i++) s += v[i] * v[i];
  const inv = 1 / Math.sqrt(s || 1);
  for (let i = 0; i < v.length; i++) v[i] *= inv;
  return v;
}
function dot(a: ArrayLike<number>, b: ArrayLike<number>): number {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += a[i] * b[i];
  return s;
}
function overlap(a: number[], b: number[]): number {
  const sb = new Set(b);
  return a.filter((x) => sb.has(x)).length / b.length;
}

// --- model loading --------------------------------------------------------------------------

/** One ONNX file of a role: the pinned file, its WebGPU file, or a variant recorded in the lock. */
type Choice = { dtype: string; onnx: string; variant: boolean; file: "pinned" | "webgpu" | "variant" };

/**
 * Files measured for a role: always the pinned file; on WebGPU with shader-f16, the role's WebGPU
 * file (production configuration); with `withVariants`, the other ONNX dtypes too.
 */
function choices(role: string, withVariants: boolean, webgpuFile: boolean): Choice[] {
  const e = lock[role];
  const out: Choice[] = [{ dtype: e.dtype, onnx: e.onnx, variant: false, file: "pinned" }];
  if (webgpuFile && e.webgpu) out.push({ dtype: e.webgpu.dtype, onnx: e.webgpu.onnx, variant: true, file: "webgpu" });
  if (withVariants) {
    for (const [dtype, v] of Object.entries(e.variants ?? {})) out.push({ dtype, onnx: v.onnx, variant: true, file: "variant" });
  }
  return out;
}

/** Transformers.js options that resolve exactly to the chosen ONNX file. */
function onnxOptions(c: Choice): { subfolder: string; model_file_name: string } {
  const suffix: Record<string, string> = { fp32: "", fp16: "_fp16", int8: "_int8", uint8: "_uint8", q8: "_quantized", q4: "_q4" };
  const slash = c.onnx.lastIndexOf("/");
  const subfolder = slash < 0 ? "" : c.onnx.slice(0, slash);
  const file = c.onnx.slice(slash + 1);
  const end = `${suffix[c.dtype]}.onnx`;
  if (suffix[c.dtype] === undefined || !file.endsWith(end)) {
    throw new Error(`${c.onnx} does not match dtype ${c.dtype}`);
  }
  return { subfolder, model_file_name: file.slice(0, -end.length) };
}

type Loaded<M> = {
  tokenizer: Awaited<ReturnType<typeof AutoTokenizer.from_pretrained>>;
  model: M;
  ms: number;
  bytes: number;
  files: string[];
  source: "network" | "cache";
  attempts: number;
};

/** Requests to other hosts (the model CDN) started at or after t0. */
function remoteRequestsSince(t0: number): number {
  return performance
    .getEntriesByType("resource")
    .filter((e) => e.startTime >= t0 && new URL(e.name).host !== location.host).length;
}

async function loadModel<M>(
  role: string,
  device: Backend,
  cls: { from_pretrained: (id: string, o: Record<string, unknown>) => Promise<M> },
  choice: Choice,
): Promise<Loaded<M>> {
  const e = lock[role];
  const sizes = new Map<string, number>();
  const progress_callback = (p: { status: string; file?: string; total?: number; loaded?: number }) => {
    if (p.file && (p.total || p.loaded)) sizes.set(p.file, Math.max(sizes.get(p.file) ?? 0, p.total ?? p.loaded ?? 0));
  };
  // A dropped connection to the CDN is retried (twice, 5 s apart); the attempts are recorded.
  for (let attempt = 1; ; attempt++) {
    const t0 = performance.now();
    try {
      const [tokenizer, model] = await Promise.all([
        AutoTokenizer.from_pretrained(e.repo, { revision: e.revision, progress_callback }),
        cls.from_pretrained(e.repo, {
          revision: e.revision,
          dtype: choice.dtype,
          device,
          progress_callback,
          ...onnxOptions(choice),
        }),
      ]);
      const ms = performance.now() - t0;
      const bytes = [...sizes.values()].reduce((a, b) => a + b, 0);
      const source = remoteRequestsSince(t0) > 0 ? "network" : "cache";
      return { tokenizer, model, ms, bytes, files: [...sizes.keys()].sort(), source, attempts: attempt };
    } catch (err) {
      const network = err instanceof TypeError && /fetch/i.test(err.message);
      if (!network || attempt >= 3) throw err;
      log(`retry ${role} [${choice.dtype}] after ${err.message}`);
      await new Promise((r) => setTimeout(r, 5000));
    }
  }
}

type AnyModel = ((inputs: Record<string, unknown>) => Promise<Record<string, Tensor>>) & { dispose: () => Promise<unknown> };
type TokenizerFn = (text: string | string[], o?: Record<string, unknown>) => Record<string, Tensor | number[]>;

// --- session --------------------------------------------------------------------------------

export interface SessionResult {
  backend: Backend;
  isolated: boolean;
  runs: Run[];
  info: Record<string, unknown>;
  hosts: string[];
  violations: typeof violations;
  errors: { gate: string; option: string; dtype: string; variant: boolean; error: string }[];
  models: Record<string, { bytes: number; files: string[] }>;
}

export async function runSession(opts: SessionOptions): Promise<SessionResult> {
  const { backend, isolated } = opts;
  const N = opts.runs ?? RUNS_DEFAULT;
  const gates = new Set(opts.gates ?? ["S1", "S2", "S3"]);
  blockLoad1 = null;
  // Variants (fp16/fp32 files): the runner decides per session (SPIKE_VARIANTS). Without an
  // explicit choice they are measured on plain WebGPU only.
  const withVariants = opts.variants ?? (backend === "webgpu" && !isolated);
  const runs: Run[] = [];
  const errors: SessionResult["errors"] = [];
  const models: SessionResult["models"] = {};
  const coldMark = "spike-models-seen";
  const cache: "cold" | "warm" = localStorage.getItem(coldMark) ? "warm" : "cold";

  const info: Record<string, unknown> = {
    user_agent: navigator.userAgent,
    cross_origin_isolated: self.crossOriginIsolated,
    gpu_in_navigator: "gpu" in navigator,
    hardware_concurrency: navigator.hardwareConcurrency,
    transformersjs: env.version,
    cache,
    variants_measured: withVariants,
  };
  let webgpuFile = false; // the per-backend fp16 file needs shader-f16
  if (backend === "webgpu") {
    const gpu = (navigator as unknown as { gpu?: { requestAdapter: () => Promise<{ info?: Record<string, string>; features?: Set<string> } | null> } }).gpu;
    const adapter = gpu ? await gpu.requestAdapter() : null;
    if (!adapter) throw new Error("WebGPU requested but no adapter is available");
    info.adapter = adapter.info ? { vendor: adapter.info.vendor, architecture: adapter.info.architecture } : {};
    info.shader_f16 = adapter.features?.has("shader-f16") ?? null;
    webgpuFile = info.shader_f16 === true;
  } else if ("gpu" in navigator) {
    throw new Error("WASM session, but navigator.gpu is still present");
  }
  info.webgpu_files_measured = webgpuFile;

  let current: Choice | null = null; // the ONNX file the rows being added belong to
  const add = async (gate: string, option: string, metric: string, unit: string, values: number[], extra: Partial<Run> = {}) => {
    const tag = current ? { dtype: current.dtype, file: current.file, variant: current.variant } : { variant: false };
    runs.push({ gate, option, backend, isolated, metric, unit, ...summarise(values), load1: blockLoad1, block_wait_s: blockWait, load1_end: await load1(), ...tag, ...extra });
    const last = runs[runs.length - 1];
    log(`${gate} ${option}${current ? ` [${current.dtype}]` : ""} ${metric}: p50 ${last.p50} p95 ${last.p95} mean ${last.mean} (n=${last.n}, load1 ${last.load1})`);
  };
  const guard = async (gate: string, option: string, fn: () => Promise<void>) => {
    try {
      await fn();
    } catch (err) {
      const msg = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
      errors.push({ gate, option, dtype: current?.dtype ?? "", variant: current?.variant ?? false, error: msg });
      log(`ERROR ${gate} ${option} [${current?.dtype}]: ${msg}`);
    }
  };

  log(`session ${backend} isolated=${isolated} coi=${self.crossOriginIsolated} cache=${cache}`);
  const [chunks, queries] = await Promise.all([getJSON<Chunk[]>("chunks.json"), getJSON<Query[]>("queries.json")]);
  const qtexts = queries.map((q) => q.text);
  if (qtexts.length < N) throw new Error(`need ${N} queries, have ${qtexts.length}`);

  // S1: embedders, retrieval and fusion
  if (gates.has("S1")) {
    const [pyDense, pyRerank, bm25Buf, vocab] = await Promise.all([
      getJSON<PyDense>("py_dense.json"),
      getJSON<PyRerank>("py_rerank.json"),
      getBin("bm25.bin"),
      getJSON<{ vocab: string[] }>("bm25-vocab.json"),
    ]);
    const bm25 = new Bm25(bm25Buf, vocab.vocab, chunks.length);
    // Browser BM25 must reproduce the Python candidates (same tokenizer and stored scores).
    current = null;
    await beginBlock();
    const bmMatch = qtexts.map((q, i) => overlap(bm25.search(q, 30), pyRerank.queries[i].candidates));
    await add("S1", "bm25", "bm25_top30_match_python", "fraction", bmMatch);

    for (const [option, role] of [["E1", "embedder"], ["E2", "embedder_alt"]] as const) {
      const dense = new Dense(await getBin(`dense_${role}.bin`));
      for (const choice of choices(role, withVariants, webgpuFile)) {
        current = choice;
        await guard("S1", option, async () => {
          const ref = pyDense[choice.variant ? `${role}@${choice.dtype}` : role];
          await beginBlock();
          const m = await loadModel<AnyModel>(role, backend, AutoModel as never, choice);
          models[`${role}@${choice.dtype}`] = { bytes: m.bytes, files: m.files };
          await add("S1", option, "load_ms", "ms", [m.ms], { cache: m.source === "network" ? "cold" : "warm", load_attempts: m.attempts });
          await add("S1", option, "load_bytes", "bytes", [m.bytes], { cache: m.source === "network" ? "cold" : "warm" });
          const tok = m.tokenizer as unknown as TokenizerFn;
          const embedOne = async (text: string) => {
            const out = await m.model(tok(text, { truncation: true }) as Record<string, unknown>);
            const h = (out.last_hidden_state ?? Object.values(out)[0]) as Tensor;
            return normalize((h.data as Float32Array).slice(0, h.dims[2]));
          };
          const prefix = lock[role].query_prefix ?? "";
          const qvecs: Float32Array[] = new Array(N);
          const qms = await timed(N, async (i) => {
            qvecs[i] = await embedOne(prefix + qtexts[i]);
          });
          await add("S1", option, "query_embed_ms", "ms", qms);
          await add("S1", option, "query_cosine_python", "cosine", qvecs.map((v, i) => dot(v, ref.queries[i])));
          if (choice.variant) {
            // Against the pinned file's vectors: what an index built from the pinned file would see.
            await add("S1", option, "query_cosine_python_pinned", "cosine", qvecs.map((v, i) => dot(v, pyDense[role].queries[i])));
          }
          const ccos: number[] = [];
          const cms: number[] = [];
          await beginBlock();
          for (let k = 0; k < pyDense.chunk_index.length; k++) {
            const t0 = performance.now();
            const v = await embedOne(chunks[pyDense.chunk_index[k]].text);
            cms.push(performance.now() - t0);
            ccos.push(dot(v, ref.chunks[k]));
          }
          await add("S1", option, "chunk_cosine_python", "cosine", ccos);
          await add("S1", option, "chunk_embed_ms", "ms", cms);
          const rf = await timed(N, async (i) => {
            rrf([bm25.search(qtexts[i], 50), dense.search(qvecs[i], 50)], 60, 50);
          });
          await add("S1", option, "retrieval_fusion_ms", "ms", rf);
          await m.model.dispose();
        });
      }
    }
  }

  // S2: cross-encoder at depth 30 and 20
  if (gates.has("S2")) {
    const pyRerank = await getJSON<PyRerank>("py_rerank.json");
    for (const choice of choices("reranker", withVariants, webgpuFile)) {
      current = choice;
      await guard("S2", "model", async () => {
        const key = (base: "scores" | "scores20") => (choice.variant ? `${base}@${choice.dtype}` : base);
        await beginBlock();
        const m = await loadModel<AnyModel>("reranker", backend, AutoModelForSequenceClassification as never, choice);
        models[`reranker@${choice.dtype}`] = { bytes: m.bytes, files: m.files };
        await add("S2", "model", "load_ms", "ms", [m.ms], { cache: m.source === "network" ? "cold" : "warm", load_attempts: m.attempts });
        await add("S2", "model", "load_bytes", "bytes", [m.bytes], { cache: m.source === "network" ? "cold" : "warm" });
        const tok = m.tokenizer as unknown as TokenizerFn;
        const score = async (q: string, texts: string[]) => {
          const inputs = tok(new Array(texts.length).fill(q), { text_pair: texts, padding: true, truncation: true });
          const out = await m.model(inputs as Record<string, unknown>);
          return Array.from(out.logits.data as Float32Array);
        };
        const top8 = (cands: number[], s: number[]) =>
          cands.map((c, j) => [c, s[j]] as const).sort((a, b) => b[1] - a[1] || a[0] - b[0]).slice(0, 8).map(([c]) => c);
        for (const depth of [30, 20]) {
          const option = `R${depth}`;
          const got: number[][] = new Array(N);
          const ms = await timed(N, async (i) => {
            const cands = pyRerank.queries[i].candidates.slice(0, depth);
            got[i] = await score(qtexts[i], cands.map((c) => chunks[c].text));
          });
          await add("S2", option, "pairs_ms", "ms", ms);
          const ov: number[] = [];
          const ovPinned: number[] = [];
          const diff: number[] = [];
          for (let i = 0; i < N; i++) {
            const row = pyRerank.queries[i];
            const cands = row.candidates.slice(0, depth);
            const py = row[key(depth === 30 ? "scores" : "scores20")] as number[];
            const pinned = depth === 30 ? row.scores : row.scores20;
            ov.push(overlap(top8(cands, got[i]), top8(cands, py)));
            ovPinned.push(overlap(top8(cands, got[i]), top8(cands, pinned)));
            diff.push(Math.max(...got[i].map((x, j) => Math.abs(x - py[j]))));
          }
          await add("S2", option, "top8_overlap_python", "fraction", ov);
          if (choice.variant) await add("S2", option, "top8_overlap_python_pinned", "fraction", ovPinned);
          await add("S2", option, "score_max_abs_diff_python", "logit", diff);
        }
        await m.model.dispose();
      });
    }
  }

  // S3: late interaction (LI1: 1-bit precomputed docs; LI2: top-30 encoded on the fly)
  if (gates.has("S3")) {
    const [pyc, top, bitsBuf] = await Promise.all([
      getJSON<PyColbert>("py_colbert.json"),
      getJSON<PyColbertTop>("colbert_fp32_top10.json"),
      getBin("colbert_1bit.bin"),
    ]);
    // 1-bit documents: u32 magic, u32 n, u32 dim, u32 offsets[n+1], packed sign bits.
    const dv = new DataView(bitsBuf);
    const nDocs = dv.getUint32(4, true);
    const dim = dv.getUint32(8, true);
    const offsets = new Uint32Array(bitsBuf, 12, nDocs + 1);
    const bits = new Uint8Array(bitsBuf, 12 + 4 * (nDocs + 1));
    const bpt = dim / 8;
    // Per query token: byte lookup tables of summed weights, so dot = 2 * sum(set bits) - total.
    const prepare1bit = (q: Float32Array[]) =>
      q.map((qv) => {
        const luts: Float32Array[] = [];
        for (let b = 0; b < bpt; b++) {
          const lut = new Float32Array(256);
          for (let v = 1; v < 256; v++) {
            const low = v & -v;
            lut[v] = lut[v ^ low] + qv[b * 8 + Math.log2(low)];
          }
          luts.push(lut);
        }
        let total = 0;
        for (let j = 0; j < dim; j++) total += qv[j];
        return { luts, total };
      });
    const maxsim1bit = (prep: ReturnType<typeof prepare1bit>, doc: number) => {
      let score = 0;
      for (const { luts, total } of prep) {
        let best = -Infinity;
        for (let t = offsets[doc]; t < offsets[doc + 1]; t++) {
          let s = 0;
          const base = t * bpt;
          for (let b = 0; b < bpt; b++) s += luts[b][bits[base + b]];
          if (2 * s - total > best) best = 2 * s - total;
        }
        score += best;
      }
      return score;
    };
    const maxsim = (q: Float32Array[], d: Float32Array[]) => {
      let score = 0;
      for (const qv of q) {
        let best = -Infinity;
        for (const dvv of d) {
          const s = dot(qv, dvv);
          if (s > best) best = s;
        }
        score += best;
      }
      return score;
    };
    const top10 = (cands: number[], s: number[]) =>
      cands.map((c, j) => [c, s[j]] as const).sort((a, b) => b[1] - a[1] || a[0] - b[0]).slice(0, 10).map(([c]) => c);
    const skip = new Set(pyc.skiplist_ids);

    for (const choice of choices("colbert", withVariants, webgpuFile)) {
      current = choice;
      await guard("S3", "model", async () => {
        await beginBlock();
        const m = await loadModel<AnyModel>("colbert", backend, AutoModel as never, choice);
        models[`colbert@${choice.dtype}`] = { bytes: m.bytes, files: m.files };
        await add("S3", "model", "load_ms", "ms", [m.ms], { cache: m.source === "network" ? "cold" : "warm", load_attempts: m.attempts });
        await add("S3", "model", "load_bytes", "bytes", [m.bytes], { cache: m.source === "network" ? "cold" : "warm" });
        const tok = m.tokenizer as unknown as TokenizerFn;

        // Tokenise like PyLate: lower-case, truncate to length-1, insert the prefix id after [CLS].
        const encode = async (texts: string[], isQuery: boolean) => {
          const maxLen = (isQuery ? pyc.query_length : pyc.document_length) - 1;
          const prefix = isQuery ? pyc.query_prefix_id : pyc.document_prefix_id;
          const ids = texts.map((t) => {
            const enc = tok(pyc.do_lower_case ? t.toLowerCase() : t, { truncation: true, max_length: maxLen, return_tensor: false });
            const x = enc.input_ids as number[];
            return [x[0], prefix, ...x.slice(1)];
          });
          const L = Math.max(...ids.map((x) => x.length));
          const flatIds = new BigInt64Array(ids.length * L);
          const flatMask = new BigInt64Array(ids.length * L);
          ids.forEach((x, b) => {
            for (let j = 0; j < L; j++) {
              flatIds[b * L + j] = BigInt(j < x.length ? x[j] : pyc.pad_id);
              flatMask[b * L + j] = j < x.length ? 1n : 0n;
            }
          });
          const out = await m.model({
            input_ids: new Tensor("int64", flatIds, [ids.length, L]),
            attention_mask: new Tensor("int64", flatMask, [ids.length, L]),
          });
          const t = Object.values(out)[0] as Tensor;
          const d = t.dims[2];
          const data = t.data as Float32Array;
          return ids.map((x, b) => {
            const vecs: Float32Array[] = [];
            for (let j = 0; j < x.length; j++) {
              if (!isQuery && skip.has(x[j])) continue;
              vecs.push(normalize(data.slice((b * L + j) * d, (b * L + j + 1) * d)));
            }
            return { ids: x, vecs };
          });
        };

        // Query token vectors vs PyLate (same token ids required).
        const qenc: { ids: number[]; vecs: Float32Array[] }[] = [];
        const qms = await timed(N, async (i) => {
          qenc[i] = (await encode([qtexts[i]], true))[0];
        });
        await add("S3", "model", "query_encode_ms", "ms", qms);
        const cos: number[] = [];
        let idMismatch = 0;
        qenc.forEach((q, i) => {
          const ref = pyc.queries[i];
          if (q.ids.join() !== ref.input_ids.join()) idMismatch++;
          const n = Math.min(q.vecs.length, ref.vectors.length);
          for (let j = 0; j < n; j++) cos.push(dot(q.vecs[j], ref.vectors[j]));
        });
        await add("S3", "model", "query_token_cosine_pylate", "cosine", cos);
        await add("S3", "model", "query_token_id_mismatch", "queries", [idMismatch]);

        await guard("S3", "LI1", async () => {
          const got: number[][] = new Array(N);
          const ms = await timed(N, async (i) => {
            const prep = prepare1bit((await encode([qtexts[i]], true))[0].vecs);
            const c = top.queries[i].candidates;
            got[i] = top10(c, c.map((d) => maxsim1bit(prep, d)));
          });
          await add("S3", "LI1", "encode_maxsim50_ms", "ms", ms);
          await add("S3", "LI1", "top10_overlap_1bit_vs_fp32", "fraction", got.map((g, i) => overlap(g, top.queries[i].top10)));
        });
        await guard("S3", "LI2", async () => {
          const got: number[][] = new Array(N);
          const ms = await timed(N, async (i) => {
            const q = (await encode([qtexts[i]], true))[0].vecs;
            const c = top.queries[i].candidates.slice(0, 30);
            const docs = await encode(c.map((d) => chunks[d].text), false);
            got[i] = top10(c, docs.map((d) => maxsim(q, d.vecs)));
          });
          await add("S3", "LI2", "encode30_maxsim_ms", "ms", ms);
          await add("S3", "LI2", "top10_overlap_vs_fp32", "fraction", got.map((g, i) => overlap(g, top.queries[i].top10_first30)));
        });
        await m.model.dispose();
      });
    }
  }

  localStorage.setItem(coldMark, "1");
  info.num_threads = env.backends.onnx.wasm?.numThreads ?? null;
  return { backend, isolated, runs, info, hosts: [...hosts].sort(), violations: [...violations], errors, models };
}

(window as unknown as { spike: unknown }).spike = { runSession, lock };
log("spike ready");
