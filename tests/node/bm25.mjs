// Test only: reads bm25.bin and bm25-vocab.json in Node and searches them with the web app's
// arithmetic, so that the Python index can be checked against JavaScript's numbers.
//
//   node tests/node/bm25.mjs DIR
//
// DIR holds bm25.bin, bm25-vocab.json and queries.json ([{terms, k}]). Prints one list of
// [index, score] per query. The layout and the formula are in inforce/index/bm25.py.
import { readFileSync } from "node:fs";
import { join } from "node:path";

const dir = process.argv[2];
const file = readFileSync(join(dir, "bm25.bin"));
const { vocab = [], idf = [] } = JSON.parse(readFileSync(join(dir, "bm25-vocab.json"), "utf8"));
const queries = JSON.parse(readFileSync(join(dir, "queries.json"), "utf8"));

const need = (ok, what) => {
  if (!ok) throw new Error(`bm25 files: ${what}`);
};

need(file.byteLength >= 40, "bm25.bin ends inside its header");
const view = new DataView(file.buffer, file.byteOffset, file.byteLength);
const [version, nTerms, nTexts, nPostings] = [0, 4, 8, 12].map((at) => view.getUint32(at, true));
const [k1, b, average] = [16, 24, 32].map((at) => view.getFloat64(at, true));
need(version === 2, `bm25.bin has version ${version}, not 2`);

const dfAt = 40;
const lengthAt = dfAt + 4 * nTerms;
const lowAt = lengthAt + 2 * nTexts;
const highAt = lowAt + nPostings;
const countAt = highAt + nPostings;
const size = countAt + nPostings;
need(file.byteLength === size, `bm25.bin has ${file.byteLength} bytes, not ${size}`);
need(nTerms > 0 && vocab.length === nTerms && idf.length === nTerms, "the files differ in terms");
need(vocab.every((w, t) => t === 0 || vocab[t - 1] < w), "the vocabulary is not strictly ascending");
need(k1 >= 0 && k1 < Infinity && b >= 0 && b <= 1, "k1 or b is out of range");

const lengths = Array.from({ length: nTexts }, (_, i) => view.getUint16(lengthAt + 2 * i, true));
const tokens = lengths.reduce((x, y) => x + y, 0);
const offsets = new Uint32Array(nTerms + 1);
let sum = 0;
for (let t = 0; t < nTerms; t++) {
  const df = view.getUint32(dfAt + 4 * t, true);
  need(df >= 1, "a df is 0");
  sum += df;
  offsets[t + 1] = sum;
}
need(sum === nPostings, "the df do not add up: a df is wrong");
need(nTexts > 0 && average === tokens / nTexts, "the average is not that of the lengths");

const ids = new Uint32Array(nPostings);
const scores = new Float32Array(nPostings);
const held = new Uint32Array(nTexts);
const norm = lengths.map((n) => k1 * (1 - b + (b * n) / average));
for (let t = 0; t < nTerms; t++) {
  const df = offsets[t + 1] - offsets[t];
  const weight = Math.fround(idf[t]);
  const want = Math.log(1 + (nTexts - df + 0.5) / (df + 0.5));
  let id = 0;
  for (let p = offsets[t]; p < offsets[t + 1]; p++) {
    const gap = file[lowAt + p] + 256 * file[highAt + p];
    need(gap >= 1 || p === offsets[t], "a gap after a term's first is 0");
    id += gap;
    need(id < nTexts, "an id is past the last text");
    const count = file[countAt + p];
    need(count >= 1, "a count is 0");
    held[id] += count;
    ids[p] = id;
    scores[p] = (weight * count) / (count + norm[id]); // stored as float32
  }
  const close = Math.abs(weight - want) <= 1e-6 * want;
  need(Number.isFinite(idf[t]) && Number.isFinite(weight) && close, "an idf is not that of its df");
}
need(held.every((n, i) => n === lengths[i]), "the counts of a text do not add up to its length");

const term = new Map(vocab.map((w, t) => [w, t]));
function search(terms, k) {
  const total = new Float32Array(nTexts); // each addition rounds to float32
  for (const w of terms) {
    const t = term.get(w);
    if (t === undefined) continue;
    for (let p = offsets[t]; p < offsets[t + 1]; p++) total[ids[p]] += scores[p];
  }
  const found = [];
  total.forEach((s, i) => s > 0 && found.push([i, s]));
  return found.sort((x, y) => y[1] - x[1] || x[0] - y[0]).slice(0, k);
}

console.log(JSON.stringify(queries.map((q) => search(q.terms, q.k))));
