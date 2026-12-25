import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { gunzipSync, gzipSync } from "node:zlib";
import { BundleError, type Reader, indexHash, readData, readFiles } from "../../src/shared/bundle.ts";
import { folderReader, made } from "./shared.ts";

type Json = any;
const small = made("small")!;
const doubt = made("doubt")!;
const read = folderReader(small.bundle);
const text = (data: ArrayBuffer | Uint8Array) => new TextDecoder().decode(data);
const bytes = (value: unknown) => new TextEncoder().encode(JSON.stringify(value)).buffer as ArrayBuffer;
const sha256 = (data: Uint8Array) => createHash("sha256").update(data).digest("hex");
const manifest: Json = JSON.parse(text(await read("manifest.json")));
const pathOf = (stem: string): string => manifest.files[stem].path;

/** The small set of files with some of them changed. */
const changed =
  (files: Record<string, ArrayBuffer | null>): Reader =>
  async (path) => {
    if (!(path in files)) return read(path);
    const data = files[path]!;
    if (data === null) throw new Error("404");
    return data;
  };

/** A manifest that is changed, and has the hash that then fits. */
async function signed(change: (m: Json) => void): Promise<[Json, ArrayBuffer]> {
  const m = structuredClone(manifest);
  change(m);
  m.index_hash = await indexHash(m);
  return [m, bytes(m)];
}

async function refused(why: BundleError["why"], reader: Reader, expected = small.python.index_hash) {
  await assert.rejects(readData(reader, expected), (e) => {
    assert.ok(e instanceof BundleError, String(e));
    assert.equal(e.why, why, e.message);
    return true;
  });
}

test("the hash of a manifest is the one that Python gives", async () => {
  for (const { bundle, python } of [small, doubt, made("corpus")].filter((x) => x !== null)) {
    const m = JSON.parse(text(await folderReader(bundle)("manifest.json")));
    assert.equal(await indexHash(m), m.index_hash);
    assert.equal(m.index_hash, python.index_hash);
  }
});

test("the files that belong to the app are read", async () => {
  const data = await readData(read, small.python.index_hash);
  assert.equal(data.docs.size, manifest.counts.documents);
  assert.equal(data.stubs.size, manifest.counts.stubs);
  assert.equal(data.timeline.known, data.docs.size + data.stubs.size + manifest.counts.stubs_left_out);
});

test("only the files that are asked for are fetched", async () => {
  const asked: string[] = [];
  await readData(async (path) => (asked.push(path), read(path)), small.python.index_hash);
  assert.deepEqual(
    asked.sort(),
    ["manifest.json", ...["docs", "stubs", "refs", "graph", "timeline"].map(pathOf)].sort(),
  );
});

test("another set of files is refused, however whole it is", async () => {
  await refused("other", folderReader(doubt.bundle));
  // a rule that no longer ends, in files whose hashes all fit
  const graph = JSON.parse(text(await read(pathOf("graph"))));
  graph.edges = graph.edges.filter((e: Json) => e.type !== "WITHDRAWN_BY");
  const raw = new Uint8Array(bytes(graph));
  const hash = sha256(raw);
  const path = `graph.${hash.slice(0, 12)}.json`;
  const [m, data] = await signed((x) => {
    x.counts.edges = graph.edges.length;
    Object.assign(x.files.graph, {
      path, bytes: raw.length, sha256: hash, raw_bytes: raw.length, raw_sha256: hash,
    });
  });
  const reader = changed({ "manifest.json": data, [path]: raw.buffer as ArrayBuffer });
  await refused("other", reader);
  await readData(reader, m.index_hash); // it is only the app's own hash that tells
});

test("a file with one changed byte is refused", async () => {
  for (const stem of ["docs", "stubs", "refs", "graph", "timeline"]) {
    const data = new Uint8Array(await read(pathOf(stem))).slice();
    const at = data.length >> 1;
    data[at] = data[at]! ^ 1;
    await refused("damaged", changed({ [pathOf(stem)]: data.buffer }));
  }
});

test("a file that is cut, longer or missing is refused", async () => {
  const data = await read(pathOf("graph"));
  await refused("damaged", changed({ [pathOf("graph")]: data.slice(0, -1) }));
  await refused("damaged", changed({ [pathOf("graph")]: new ArrayBuffer(0) }));
  await refused("unreachable", changed({ [pathOf("graph")]: null }));
  await refused("unreachable", changed({ "manifest.json": null }));
});

test("a manifest that is damaged is refused", async () => {
  const whole = await read("manifest.json");
  for (const n of [0, 1, whole.byteLength >> 1, whole.byteLength - 3]) {
    await refused("damaged", changed({ "manifest.json": whole.slice(0, n) }));
  }
  for (const other of [[], 3, null, {}, { schema: 5 }, { schema: 5, files: [] }, { schema: 5, files: { docs: 1 } }]) {
    await refused("damaged", changed({ "manifest.json": bytes(other) }));
  }
  await refused("damaged", changed({ "manifest.json": bytes({ ...manifest, snapshot_hash: "0".repeat(64) }) }));
});

test("a page of the host's own, in the place of a file, is refused", async () => {
  const page = new TextEncoder().encode("<!doctype html><title>Not found</title>").buffer as ArrayBuffer;
  await refused("damaged", changed({ "manifest.json": page }));
  await refused("damaged", changed({ [pathOf("docs")]: page }));
});

test("files of another form are refused", async () => {
  await refused("other", changed({ "manifest.json": bytes({ ...manifest, schema: 4 }) }));
  for (const change of [
    (m: Json) => delete m.files.timeline,
    (m: Json) => (m.files.bm25 = m.files.docs),
    (m: Json) => (m.files.docs.path = "../docs.json"),
    (m: Json) => (m.files.docs.path = "https://example.org/docs.json"),
    (m: Json) => (m.files.docs.encoding = "gzip"),
    (m: Json) => delete m.files.docs.raw_sha256,
    (m: Json) => delete m.counts,
    (m: Json) => delete m.sources,
  ]) {
    const [m, data] = await signed(change);
    await refused("damaged", changed({ "manifest.json": data }), m.index_hash);
  }
});

test("files that hold more or less than the manifest counts are refused", async () => {
  for (const name of ["documents", "stubs", "references", "edges", "days"]) {
    const [m, data] = await signed((x) => (x.counts[name] += 1));
    await refused("damaged", changed({ "manifest.json": data }), m.index_hash);
  }
});

test("a packed file is checked as served and unpacked", async () => {
  const { files } = await readFiles(read, small.python.index_hash, ["dense"]);
  assert.equal(sha256(new Uint8Array(files.dense!)), manifest.files.dense.raw_sha256);

  const raw = new Uint8Array(files.dense!).slice();
  raw[raw.length - 3] = raw[raw.length - 3]! ^ 1;
  const body = gzipSync(raw);
  const path = `dense.${sha256(body).slice(0, 12)}.bin`;
  const [m, data] = await signed((x) =>
    Object.assign(x.files.dense, { path, bytes: body.length, sha256: sha256(body) }),
  );
  assert.equal(m.index_hash, manifest.index_hash, "the hash is not of the packing");
  const reader = changed({ "manifest.json": data, [path]: new Uint8Array(body).buffer });
  await assert.rejects(readFiles(reader, m.index_hash, ["dense"]), { why: "damaged" });
});

test("a packed file that is not the one listed is refused, even if it unpacks to the right one", async () => {
  const body = new Uint8Array(await read(pathOf("dense"))).slice();
  body[4] = body[4]! ^ 1; // in the time that a gzip file has in its head, which unpacking passes over
  assert.equal(sha256(gunzipSync(body)), manifest.files.dense.raw_sha256);
  const reader = changed({ [pathOf("dense")]: body.buffer });
  await assert.rejects(readFiles(reader, small.python.index_hash, ["dense"]), { why: "damaged" });
});
