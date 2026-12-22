/**
 * Browser spike, part 2: on-device answers (gate S4 of the spike's decision, WebGPU only).
 *
 * Both models come from models.lock.json (llm_main, llm_small: WebLLM id, revision-pinned model
 * URL, commit-pinned model library). WebLLM 0.2.89 downloads them from its own hosts into Cache
 * Storage. `window.answerSpike` exposes three steps the runner (answer.spec.ts) calls in separate
 * pages: `cached(role)`, `cold(role)` (download and first load) and `warm(role, n)` (load from the
 * cache, one uncounted warm-up, then n questions). Nothing is decided here.
 *
 * Each question is a spike query with its top-6 spike chunks (the Python cross-encoder's order over
 * the fused top-30, py_rerank.json), answered under the draft claims schema with max_tokens 400.
 * Qwen3 runs with thinking off (extra_body.enable_thinking false, from the lock's `chat`).
 */
import {
  type AppConfig,
  type ChatCompletionChunk,
  type ChatCompletionRequestStreaming,
  MLCEngine,
  hasModelInCache,
} from "@mlc-ai/web-llm";
import lockJson from "../../models.lock.json";

type LlmEntry = {
  source: "webllm";
  model_id: string;
  model_url: string;
  model_lib: string;
  overrides: Record<string, number>;
  vram_required_MB: number;
  low_resource_required: boolean;
  chat: { enable_thinking?: boolean };
  size_bytes: number;
};
const lock = lockJson as unknown as Record<string, LlmEntry>;
export const LLM_ROLES = ["llm_main", "llm_small"] as const;
type Role = (typeof LLM_ROLES)[number];

export const MAX_TOKENS = 400;
export const TOP_K = 6;

/** Draft claims schema (the answer feature, if built, fixes the final one). */
export const CLAIMS_SCHEMA = {
  type: "object",
  properties: {
    claims: {
      type: "array",
      items: {
        type: "object",
        properties: { text: { type: "string" }, chunk_id: { type: "string" }, quote: { type: "string" } },
        required: ["text", "chunk_id", "quote"],
        additionalProperties: false,
      },
    },
    refuse: { type: "boolean" },
    need_more: { type: "boolean" },
  },
  required: ["claims", "refuse", "need_more"],
  additionalProperties: false,
} as const;

export const SYSTEM_PROMPT = [
  "You answer questions about Reserve Bank of India (RBI) directions using only the chunks given to you.",
  'Reply with one JSON object and nothing else: {"claims":[{"text":"...","chunk_id":"...","quote":"..."}],"refuse":false,"need_more":false}.',
  "Each claim's text states one fact that answers the question. chunk_id is the id, in square brackets, of the chunk the fact comes from.",
  "quote is a short passage copied exactly, character for character, from that chunk, that supports the claim.",
  "Give at most 3 claims.",
  'If the chunks do not answer the question, reply {"claims":[],"refuse":true,"need_more":false}. If they answer only part of it, set need_more to true.',
].join("\n");

const BASE = new URL("./", location.href);

function appConfig(): AppConfig {
  return {
    model_list: LLM_ROLES.map((r) => {
      const e = lock[r];
      return {
        model: e.model_url,
        model_id: e.model_id,
        model_lib: e.model_lib,
        overrides: e.overrides,
        vram_required_MB: e.vram_required_MB,
        low_resource_required: e.low_resource_required,
      };
    }),
    cacheBackend: "cache",
  };
}

// --- observers ------------------------------------------------------------------------------

const violations: { directive: string; blocked: string; source: string }[] = [];
document.addEventListener("securitypolicyviolation", (e) => {
  violations.push({ directive: e.violatedDirective, blocked: e.blockedURI, source: e.sourceFile });
});

function log(msg: string): void {
  console.log(msg);
  const el = document.getElementById("log");
  if (el) el.textContent += msg + "\n";
}

type Quiet = { load1: number; waited_s: number };
async function waitQuiet(): Promise<Quiet | null> {
  const f = (window as unknown as { spikeWaitQuiet?: () => Promise<Quiet> }).spikeWaitQuiet;
  return f ? f() : null;
}

// --- data -----------------------------------------------------------------------------------

type Chunk = { id: string; doc_id: string; text: string; tokens: number };
type Query = { id: string; text: string; doc_id: string };
type PyRerank = { queries: { candidates: number[]; scores: number[] }[] };

async function getJSON<T>(name: string): Promise<T> {
  const r = await fetch(new URL(`data/${name}`, BASE));
  if (!r.ok) throw new Error(`data/${name}: HTTP ${r.status}`);
  return (await r.json()) as T;
}

export type Question = { id: string; text: string; chunks: { id: string; text: string }[] };

/** The first n spike queries, each with its top-6 chunks by the Python cross-encoder score. */
async function questions(n: number): Promise<Question[]> {
  const [chunks, queries, rerank] = await Promise.all([
    getJSON<Chunk[]>("chunks.json"),
    getJSON<Query[]>("queries.json"),
    getJSON<PyRerank>("py_rerank.json"),
  ]);
  return queries.slice(0, n).map((q, i) => {
    const row = rerank.queries[i];
    const top = row.candidates
      .map((c, j) => [c, row.scores[j]] as const)
      .sort((a, b) => b[1] - a[1] || a[0] - b[0])
      .slice(0, TOP_K)
      .map(([c]) => ({ id: chunks[c].id, text: chunks[c].text }));
    return { id: q.id, text: q.text, chunks: top };
  });
}

export function userPrompt(q: Question): string {
  return `Question: ${q.text}\n\nChunks:\n\n` + q.chunks.map((c) => `[${c.id}]\n${c.text}`).join("\n\n");
}

// --- checks ---------------------------------------------------------------------------------

type Claims = { claims: { text: string; chunk_id: string; quote: string }[]; refuse: boolean; need_more: boolean };

/** True if `x` matches CLAIMS_SCHEMA exactly (required keys, types, no extra keys). */
export function schemaValid(x: unknown): x is Claims {
  if (typeof x !== "object" || x === null || Array.isArray(x)) return false;
  const o = x as Record<string, unknown>;
  const keys = Object.keys(o).sort().join();
  if (keys !== "claims,need_more,refuse") return false;
  if (typeof o.refuse !== "boolean" || typeof o.need_more !== "boolean" || !Array.isArray(o.claims)) return false;
  return o.claims.every((c) => {
    if (typeof c !== "object" || c === null || Array.isArray(c)) return false;
    const k = Object.keys(c).sort().join();
    const r = c as Record<string, unknown>;
    return k === "chunk_id,quote,text" && typeof r.text === "string" && typeof r.chunk_id === "string" && typeof r.quote === "string";
  });
}

/** Strips an empty think block, if the model echoed one, before parsing. */
function stripThink(s: string): string {
  return s.replace(/^\s*<think>[\s\S]*?<\/think>\s*/, "");
}

/** A cited chunk id as the prompt writes it ("[rbi:md:1#0001]") or bare: the bare id. */
export function chunkKey(id: string): string {
  const s = id.trim();
  const m = /^\[(.*)\]$/.exec(s);
  return (m ? m[1] : s).trim();
}

/** Loose form of a quote or chunk for the diagnostic count: NFKC, curly quotes and en/em dashes
 * made plain, whitespace collapsed. Not the app's quote verifier, which is textnorm's. */
export function looseText(s: string): string {
  return s
    .normalize("NFKC")
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/[\u201c\u201d]/g, '"')
    .replace(/[\u2013\u2014]/g, "-")
    .replace(/\s+/g, " ")
    .trim();
}

// --- engine ---------------------------------------------------------------------------------

let engine: MLCEngine | null = null;
const progress: { t: number; text: string; progress: number }[] = [];

async function load(role: Role): Promise<{ ms: number; progress_last: string }> {
  const e = lock[role];
  engine = new MLCEngine({
    appConfig: appConfig(),
    initProgressCallback: (p) => {
      progress.push({ t: Math.round(performance.now()), text: p.text, progress: p.progress });
    },
  });
  const t0 = performance.now();
  await engine.reload(e.model_id);
  return { ms: performance.now() - t0, progress_last: progress.at(-1)?.text ?? "" };
}

function errorInfo(err: unknown): { error: string; error_kind: "network" | "other" } {
  const msg = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
  const network = /fetch|network|cors|load failed|ERR_/i.test(msg);
  return { error: msg, error_kind: network ? "network" : "other" };
}

export async function cached(role: Role): Promise<boolean> {
  return hasModelInCache(lock[role].model_id, appConfig());
}

export interface ColdResult {
  ok: boolean;
  ms: number | null;
  was_cached: boolean;
  storage_before: number | null;
  storage_after: number | null;
  progress_last: string;
  error: string | null;
  error_kind: string | null;
  violations: typeof violations;
}

/** First load with an empty cache: download every file and initialise the engine. */
export async function cold(role: Role): Promise<ColdResult> {
  const wasCached = await cached(role);
  const before = (await navigator.storage.estimate()).usage ?? null;
  log(`cold ${role} (${lock[role].model_id}); cached before: ${wasCached}`);
  try {
    const r = await load(role);
    const after = (await navigator.storage.estimate()).usage ?? null;
    await engine!.unload();
    engine = null;
    log(`cold ${role}: ${(r.ms / 1000).toFixed(1)} s`);
    return { ok: true, ms: r.ms, was_cached: wasCached, storage_before: before, storage_after: after, progress_last: r.progress_last, error: null, error_kind: null, violations: [...violations] };
  } catch (err) {
    const info = errorInfo(err);
    log(`cold ${role} failed: ${info.error}`);
    return { ok: false, ms: null, was_cached: wasCached, storage_before: before, storage_after: null, progress_last: progress.at(-1)?.text ?? "", ...info, violations: [...violations] };
  }
}

export interface AnswerRow {
  id: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  first_token_ms: number | null;
  total_ms: number;
  webllm_ttft_s: number | null;
  webllm_e2e_s: number | null;
  prefill_tokens_per_s: number | null;
  decode_tokens_per_s: number | null;
  finish_reason: string | null;
  json_valid: boolean;
  schema_valid: boolean;
  claims: number | null;
  refuse: boolean | null;
  need_more: boolean | null;
  chunk_ids_known: boolean | null;
  quotes_verbatim: number | null;
  quotes_verbatim_any: number | null;
  quotes_loose: number | null;
  output: string;
  load1: number | null;
  block_wait_s: number | null;
  error?: string;
}

async function ask(role: Role, q: Question): Promise<Omit<AnswerRow, "load1" | "block_wait_s">> {
  const e = lock[role];
  const req: ChatCompletionRequestStreaming = {
    messages: [
      { role: "system", content: SYSTEM_PROMPT },
      { role: "user", content: userPrompt(q) },
    ],
    stream: true,
    stream_options: { include_usage: true },
    max_tokens: MAX_TOKENS,
    temperature: 0,
    response_format: { type: "json_object", schema: JSON.stringify(CLAIMS_SCHEMA) },
    ...(e.chat.enable_thinking === false ? { extra_body: { enable_thinking: false } } : {}),
  };
  const t0 = performance.now();
  let first: number | null = null;
  let text = "";
  let finish: string | null = null;
  let usage: ChatCompletionChunk["usage"] | undefined;
  const stream = await engine!.chat.completions.create(req);
  for await (const c of stream) {
    const d = c.choices[0]?.delta?.content;
    if (d) {
      if (first === null) first = performance.now() - t0;
      text += d;
    }
    if (c.choices[0]?.finish_reason) finish = c.choices[0].finish_reason;
    if (c.usage) usage = c.usage;
  }
  const total = performance.now() - t0;
  let parsed: unknown = undefined;
  let jsonValid = false;
  try {
    parsed = JSON.parse(stripThink(text));
    jsonValid = true;
  } catch {
    /* truncated or not JSON */
  }
  const valid = jsonValid && schemaValid(parsed);
  const ids = new Map(q.chunks.map((c) => [c.id, c.text]));
  const claims = valid ? (parsed as Claims).claims : null;
  const extra = (usage as unknown as { extra?: Record<string, number> } | undefined)?.extra;
  return {
    id: q.id,
    prompt_tokens: usage?.prompt_tokens ?? null,
    completion_tokens: usage?.completion_tokens ?? null,
    first_token_ms: first,
    total_ms: total,
    webllm_ttft_s: extra?.time_to_first_token_s ?? null,
    webllm_e2e_s: extra?.e2e_latency_s ?? null,
    prefill_tokens_per_s: extra?.prefill_tokens_per_s ?? null,
    decode_tokens_per_s: extra?.decode_tokens_per_s ?? null,
    finish_reason: finish,
    json_valid: jsonValid,
    schema_valid: valid,
    claims: claims ? claims.length : null,
    refuse: valid ? (parsed as Claims).refuse : null,
    need_more: valid ? (parsed as Claims).need_more : null,
    // Diagnostics for a later answer verifier (not spike criteria). Cited ids are looked up
    // without the square
    // brackets the prompt writes around them.
    chunk_ids_known: claims ? claims.every((c) => ids.has(chunkKey(c.chunk_id))) : null,
    // The quote is an exact substring of the chunk its claim cites.
    quotes_verbatim: claims ? claims.filter((c) => c.quote.length > 0 && (ids.get(chunkKey(c.chunk_id)) ?? "").includes(c.quote)).length : null,
    // ... of any of the question's chunks (the cited id may be wrong).
    quotes_verbatim_any: claims ? claims.filter((c) => c.quote.length > 0 && q.chunks.some((k) => k.text.includes(c.quote))).length : null,
    // ... of any of them once both are loosened (looseText); the rest were altered.
    quotes_loose: claims ? claims.filter((c) => c.quote.length > 0 && q.chunks.some((k) => looseText(k.text).includes(looseText(c.quote)))).length : null,
    output: text,
  };
}

export interface WarmResult {
  ok: boolean;
  ms: number | null;
  load1: number | null;
  error: string | null;
  error_kind: string | null;
  warmup: Omit<AnswerRow, "load1" | "block_wait_s"> | null;
  questions: AnswerRow[];
  violations: typeof violations;
}

/** Load from the cache (timed), one uncounted warm-up question, then n timed questions. */
export async function warm(role: Role, n: number): Promise<WarmResult> {
  const qs = await questions(n);
  const before = await waitQuiet();
  let ms: number;
  try {
    if (!(await cached(role))) throw new Error(`${role} is not in the cache; run the cold step first`);
    ms = (await load(role)).ms;
  } catch (err) {
    return { ok: false, ms: null, load1: before?.load1 ?? null, ...errorInfo(err), warmup: null, questions: [], violations: [...violations] };
  }
  log(`warm ${role}: ${(ms / 1000).toFixed(1)} s`);
  const rows: AnswerRow[] = [];
  let warmup: WarmResult["warmup"] = null;
  try {
    warmup = await ask(role, qs[0]); // grammar and shader compilation; not counted
    for (const q of qs) {
      const quiet = await waitQuiet();
      const r = await ask(role, q);
      rows.push({ ...r, load1: quiet ? Math.round(quiet.load1 * 100) / 100 : null, block_wait_s: quiet?.waited_s ?? null });
      log(`${role} ${q.id}: first ${r.first_token_ms?.toFixed(0)} ms, total ${r.total_ms.toFixed(0)} ms, prompt ${r.prompt_tokens}, out ${r.completion_tokens}, ${r.finish_reason}, schema ${r.schema_valid}`);
    }
  } catch (err) {
    const info = errorInfo(err);
    log(`${role} failed: ${info.error}`);
    await engine?.unload();
    engine = null;
    return { ok: false, ms, load1: before?.load1 ?? null, ...info, warmup, questions: rows, violations: [...violations] };
  }
  await engine!.unload();
  engine = null;
  return { ok: true, ms, load1: before?.load1 ?? null, error: null, error_kind: null, warmup, questions: rows, violations: [...violations] };
}

async function adapter(): Promise<Record<string, unknown>> {
  const gpu = (navigator as unknown as { gpu?: { requestAdapter: () => Promise<{ info?: Record<string, string>; features?: Set<string> } | null> } }).gpu;
  const a = gpu ? await gpu.requestAdapter() : null;
  return {
    webgpu: !!a,
    adapter: a?.info ? { vendor: a.info.vendor, architecture: a.info.architecture } : null,
    shader_f16: a?.features?.has("shader-f16") ?? null,
    cross_origin_isolated: self.crossOriginIsolated,
    user_agent: navigator.userAgent,
  };
}

(window as unknown as { answerSpike: unknown }).answerSpike = {
  cached,
  cold,
  warm,
  adapter,
  progress: () => progress,
  prompt: async (n: number) => (await questions(n)).map((q) => ({ id: q.id, text: q.text, chunk_ids: q.chunks.map((c) => c.id) })),
  config: () => ({ system_prompt: SYSTEM_PROMPT, schema: CLAIMS_SCHEMA, max_tokens: MAX_TOKENS, top_k: TOP_K, temperature: 0 }),
};
log("answer spike ready");
