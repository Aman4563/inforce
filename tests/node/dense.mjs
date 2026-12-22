// Test only: searches dense.bin in Node with the web app's arithmetic, so that the Python
// search can be checked against JavaScript's numbers.
//
//   node tests/node/dense.mjs DIR K
//
// DIR holds dense.bin and query.f32 (the query vector). Prints the best K as [index, score], then
// on stderr the milliseconds of the search. The layout and the order of the sum are in
// inforce/index/dense.py.
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [dir, k] = [process.argv[2], Number(process.argv[3])];
const file = readFileSync(join(dir, "dense.bin"));
if (file.byteLength < 8) throw new Error("dense.bin ends inside its header");
const view = new DataView(file.buffer, file.byteOffset, file.byteLength);
const [n, dim] = [view.getUint32(0, true), view.getUint32(4, true)];
const scaleAt = 8 + n * dim + ((4 - ((n * dim) % 4)) % 4);
if (file.byteLength !== scaleAt + 4 * n) throw new Error("dense.bin has the wrong length");
const codes = new Int8Array(file.buffer, file.byteOffset + 8, n * dim);

const raw = readFileSync(join(dir, "query.f32"));
if (raw.byteLength !== 4 * dim) throw new Error("the query has another dimension");
const q = Float64Array.from({ length: dim }, (_, j) => raw.readFloatLE(4 * j));

const start = performance.now();
const found = [];
for (let i = 0; i < n; i++) {
  let total = 0; // float64, from dimension 0 up
  for (let j = 0, at = i * dim; j < dim; j++) total += codes[at + j] * q[j];
  found.push([i, Math.fround(total * view.getFloat32(scaleAt + 4 * i, true))]);
}
found.sort((x, y) => y[1] - x[1] || x[0] - y[0]);
console.error(performance.now() - start);
console.log(JSON.stringify(found.slice(0, k)));
