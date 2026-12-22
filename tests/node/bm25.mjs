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
const { vocab, idf } = JSON.parse(readFileSync(join(dir, "bm25-vocab.json"), "utf8"));
const queries = JSON.parse(readFileSync(join(dir, "queries.json"), "utf8"));

const view = new DataView(file.buffer, file.byteOffset, file.byteLength);
const [version, nTerms, nTexts, nPostings] = [0, 4, 8, 12].map((at) => view.getUint32(at, true));
const [k1, b, average] = [16, 24, 32].map((at) => view.getFloat64(at, true));
if (version !== 2 || nTerms !== vocab.length) throw new Error("not a version 2 bm25.bin");

const dfAt = 40;
const lengthAt = dfAt + 4 * nTerms;
const lowAt = lengthAt + 2 * nTexts;
const highAt = lowAt + nPostings;
const countAt = highAt + nPostings;
if (file.byteLength !== countAt + nPostings) throw new Error("wrong length");

const offsets = new Uint32Array(nTerms + 1);
const ids = new Uint32Array(nPostings);
const scores = new Float32Array(nPostings);
const norm = new Float64Array(nTexts);
for (let i = 0; i < nTexts; i++) {
  norm[i] = k1 * (1 - b + (b * view.getUint16(lengthAt + 2 * i, true)) / average);
}
for (let t = 0; t < nTerms; t++) {
  offsets[t + 1] = offsets[t] + view.getUint32(dfAt + 4 * t, true);
  const weight = Math.fround(idf[t]);
  let id = 0;
  for (let p = offsets[t]; p < offsets[t + 1]; p++) {
    id += file[lowAt + p] + 256 * file[highAt + p];
    const count = file[countAt + p];
    ids[p] = id;
    scores[p] = (weight * count) / (count + norm[id]); // stored as float32
  }
}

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
