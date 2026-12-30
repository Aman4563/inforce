// Reads the data files that `inforce bundle build` writes (inforce/index/bundle.py), and refuses
// any but the ones this app was made for: with other files a rule could look as if it were in force
// when it is not. The app carries the hash of the right ones, so files that fit each other but not
// the app are refused too. bundle-schema.json describes every field.
import {
  type Doc,
  type DocumentAmendment,
  type Edge,
  Graph,
  type ParagraphChange,
  type Stub,
} from "./status.ts";

export const SCHEMA = 7;
const MANIFEST = "manifest.json";
/** Every file there must be, and the one there may be. */
const FILES: Record<string, "json" | "bin"> = {
  chunks: "json", docs: "json", stubs: "json", refs: "json", graph: "json", timeline: "json",
  quotes: "json", dense: "bin",
};
const MAY_BE = "eval";
/** What the page needs. The others are for searching by a question. */
const NEEDED = ["docs", "stubs", "refs", "graph", "timeline"] as const;

/** How long after its issue a rule began: of the `held` ones `later` name a day after it, the last of
 * them `days` after it. `years` whole ones cover them all. */
export interface Wait {
  held: number;
  later: number;
  days: number;
  years: number;
}

/** Where to look for what took the place of a rule on `list`, if nothing else says how it ended: among
 * the Directions of `day` and among those of the day on which RBI withdrew the most. `only` gives the one
 * of the two days to which RBI's own text shows that a rule belongs (inforce/graph/signpost.py). */
export interface Signpost {
  list: string;
  day: string;
  only: Record<string, string>;
}

/** `begins`, `later`, `early`, `updates`, `question_from` and `search_words` are only there where they say
 * something. */
export interface DocRow extends Doc {
  kind: "md" | "nt";
  title: string;
  entity_types: string[];
  listed_status: string;
  /** RBI's page, as text: "www.rbi.org.in/…". */
  address: string;
  /** Days on which RBI changed its text, by RBI's own notes, and no link says how. Its last update
   * is `version_date`. */
  updates?: string[];
  /** What somebody may type who looks for it by its subject: words of ours, not of RBI's. */
  search_words?: string[];
  /** RBI's page is only a cover note: the text that it announces or encloses is in a file that is not held. */
  cover?: true;
  /** RBI's page is a letter that says what changes, and the text that it encloses is in a file that is not held. */
  encloses?: true;
}

export interface StubRow extends Stub {
  page_state: string | null;
}

export interface EdgeRow extends Edge {
  evidence: {
    doc_id: string;
    para_id: string | null;
    chunk_id: string | null;
    anchor: string | null;
    matched_by: string | null;
  };
  only_adds?: boolean;
}

/** How many of all known documents held, from each day to the next one listed. */
export interface Timeline {
  /** The day RBI's lists were read. What it has published since is in none of the files. */
  as_of: string | null;
  known: number;
  days: string[];
  in_force: number[];
  unknown: number[];
  /** By day, how many it withdrew that we can tell apart. On the day of a notice that gives a number,
   * `rbi_count` is that one: it counts also those that go on a later day. */
  withdrawn: { day: string; circulars: number; rbi_count?: number | null }[];
}

export interface Files {
  docs: DocRow[];
  stubs: StubRow[];
  /** One spelling of a number, to the documents that have it. */
  refs: Record<string, string[]>;
  graph: {
    paragraphs: Record<string, { numbers: (string | null)[]; rules: string }>;
    twins: [string, string][];
    added_later: Record<string, string>;
    last_endnote: Record<string, string>;
    wait: Wait;
    signpost: Signpost | null;
    /** By a list of RBI's or its great notice, and by rule, the numbers by which it has the rule there, if none
     * of them is one of the rule's own. */
    listed_as: Record<string, Record<string, string[]>>;
    /** By rule, the documents that say they took in a part of it. */
    taken_in_part: Record<string, string[]>;
    edges: EdgeRow[];
    paragraph_changes: ParagraphChange[];
    document_amendments: (DocumentAmendment & { doc_id: string })[];
  };
  timeline: Timeline;
}

export interface Data {
  files: Files;
  graph: Graph;
  /** The amendments that only put something new in. */
  adds: ReadonlySet<string>;
  docs: ReadonlyMap<string, DocRow>;
  stubs: ReadonlyMap<string, StubRow>;
  timeline: Timeline;
  counts: Record<string, number>;
  /** The line that credits RBI. */
  attribution: string;
}

interface FileEntry {
  path: string;
  encoding: "gzip" | null;
  bytes: number;
  sha256: string;
  raw_bytes: number;
  raw_sha256: string;
}

interface Manifest {
  schema: number;
  index_hash: string;
  counts: Record<string, number>;
  files: Record<string, FileEntry>;
  sources: { rbi: { attribution: string } };
}

/** Gives a file of the folder that holds the manifest. Throws if it cannot be had. */
export type Reader = (path: string) => Promise<ArrayBuffer>;

/** Why the files are not used: one could not be fetched, they are whole but not this app's, or
 * they are not whole. */
export class BundleError extends Error {
  readonly why: "unreachable" | "other" | "damaged";
  constructor(why: BundleError["why"], message: string) {
    super(message);
    this.name = "BundleError";
    this.why = why;
  }
}

const damaged = (what: string) => new BundleError("damaged", what);

async function sha256(data: BufferSource): Promise<string> {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(hash, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** JSON with sorted keys and no spaces, as Python writes it. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  const entries = Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1));
  return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
}

/** The hash of all that a manifest says, but the hash itself and how each file is packed. */
export async function indexHash(manifest: object): Promise<string> {
  const { index_hash: _, files, ...rest } = manifest as Manifest;
  const own = Object.fromEntries(
    Object.entries(files).map(([stem, { path: _p, bytes: _b, sha256: _s, ...f }]) => [stem, f]),
  );
  return sha256(new TextEncoder().encode(canonical({ ...rest, files: own })));
}

const isObject = (x: unknown): x is Record<string, unknown> =>
  typeof x === "object" && x !== null && !Array.isArray(x);

async function fetched(read: Reader, path: string): Promise<ArrayBuffer> {
  try {
    return await read(path);
  } catch (e) {
    throw new BundleError("unreachable", `${path}: ${e instanceof Error ? e.message : e}`);
  }
}

function parsed(data: ArrayBuffer, path: string): unknown {
  try {
    return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(data));
  } catch {
    throw damaged(`${path} cannot be read`);
  }
}

/** An entry says where a file is only in the way the build writes it, so never somewhere else. */
function isEntry(stem: string, f: unknown): f is FileEntry {
  const ext = FILES[stem] ?? "json";
  return (
    isObject(f) &&
    [f.sha256, f.raw_sha256].every((h) => typeof h === "string" && /^[0-9a-f]{64}$/.test(h)) &&
    [f.bytes, f.raw_bytes].every((n) => Number.isInteger(n)) &&
    f.path === `${stem}.${(f.sha256 as string).slice(0, 12)}.${ext}` &&
    f.encoding === (ext === "bin" ? "gzip" : null)
  );
}

async function readManifest(read: Reader, expected: string): Promise<Manifest> {
  const m = parsed(await fetched(read, MANIFEST), MANIFEST);
  if (!isObject(m) || typeof m.schema !== "number") throw damaged(`${MANIFEST} is not a manifest`);
  if (m.schema !== SCHEMA) throw new BundleError("other", `schema ${m.schema}, not ${SCHEMA}`);
  const { files, counts, sources } = m;
  if (!isObject(files) || !isObject(counts) || !isObject(sources) || !isObject(sources.rbi)) {
    throw damaged(`${MANIFEST} is not complete`);
  }
  const listed = Object.keys(files);
  if (
    Object.keys(FILES).some((stem) => !(stem in files)) ||
    listed.some((stem) => !(stem in FILES) && stem !== MAY_BE) ||
    !listed.every((stem) => isEntry(stem, files[stem]))
  ) {
    throw damaged(`${MANIFEST} does not list the files as the build does`);
  }
  if (m.index_hash !== (await indexHash(m))) throw damaged(`${MANIFEST} does not fit its hash`);
  if (m.index_hash !== expected) {
    throw new BundleError("other", `these are the files ${m.index_hash}, not ${expected}`);
  }
  return m as unknown as Manifest;
}

async function unpacked(data: ArrayBuffer, path: string): Promise<ArrayBuffer> {
  try {
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream("gzip"));
    return await new Response(stream).arrayBuffer();
  } catch {
    throw damaged(`${path} cannot be unpacked`);
  }
}

async function readFile(read: Reader, f: FileEntry): Promise<ArrayBuffer> {
  const data = await fetched(read, f.path);
  if (data.byteLength !== f.bytes || (await sha256(data)) !== f.sha256) {
    throw damaged(`${f.path} is not the file the manifest lists`);
  }
  const raw = f.encoding === "gzip" ? await unpacked(data, f.path) : data;
  if (raw.byteLength !== f.raw_bytes || (await sha256(raw)) !== f.raw_sha256) {
    throw damaged(`${f.path} unpacks to something else`);
  }
  return raw;
}

/** The manifest and some of the files, unpacked, each checked by length and hash. `expected` is the
 * hash that the app carries. Throws a BundleError. */
export async function readFiles<Stem extends string>(
  read: Reader,
  expected: string,
  stems: readonly Stem[],
): Promise<{ manifest: Manifest; files: Record<Stem, ArrayBuffer> }> {
  const manifest = await readManifest(read, expected);
  const files = await Promise.all(
    stems.map(async (stem) => [stem, await readFile(read, manifest.files[stem]!)] as const),
  );
  return { manifest, files: Object.fromEntries(files) as Record<Stem, ArrayBuffer> };
}

function grouped<T, K extends string>(rows: readonly (T & Record<K, string>)[], key: K): Map<string, T[]> {
  const out = new Map<string, T[]>();
  for (const row of rows) {
    const held = out.get(row[key]);
    if (held) held.push(row);
    else out.set(row[key], [row]);
  }
  return out;
}

export function graphOf(files: Pick<Files, "docs" | "stubs" | "graph">): Graph {
  const g = files.graph;
  return new Graph({
    docs: files.docs,
    paragraphs: new Map(Object.entries(g.paragraphs).map(([id, p]) => [id, p.numbers.length])),
    stubs: files.stubs,
    edges: g.edges,
    twins: g.twins,
    added_later: g.added_later,
    last_endnote: g.last_endnote,
    wait: g.wait,
    changes: grouped(g.paragraph_changes, "para_id"),
    warnings: grouped(g.document_amendments, "doc_id"),
  });
}

/** Everything that the page shows. Throws a BundleError if the files are not exactly the app's. */
export async function readData(read: Reader, expected: string): Promise<Data> {
  const { manifest, files: raw } = await readFiles(read, expected, NEEDED);
  const files = Object.fromEntries(
    NEEDED.map((stem) => [stem, parsed(raw[stem], stem)]),
  ) as unknown as Files;
  const held: Record<string, number> = {
    documents: files.docs.length,
    stubs: files.stubs.length,
    references: Object.keys(files.refs).length,
    edges: files.graph.edges.length,
    days: files.timeline.days.length,
  };
  for (const [name, n] of Object.entries(held)) {
    if (manifest.counts[name] !== n) throw damaged(`${n} ${name}, not ${manifest.counts[name]}`);
  }
  return {
    files,
    graph: graphOf(files),
    adds: new Set(files.graph.edges.filter((e) => e.only_adds === true).map((e) => e.id)),
    docs: new Map(files.docs.map((d) => [d.id, d])),
    stubs: new Map(files.stubs.map((s) => [s.id, s])),
    timeline: files.timeline,
    counts: manifest.counts,
    attribution: manifest.sources.rbi.attribution,
  };
}
