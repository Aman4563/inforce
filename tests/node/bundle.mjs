// Test only: opens a bundle the way a browser can, with DecompressionStream and Web Crypto.
//
//   node tests/node/bundle.mjs DIR
//
// Prints the sha256 of each file, unpacked, by stem. Fails if a file as served, or unpacked, is
// not the one the manifest lists.
import { readFileSync } from "node:fs";
import { join } from "node:path";

const dir = process.argv[2];
const manifest = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"));
const sha256 = async (data) =>
  Buffer.from(await crypto.subtle.digest("SHA-256", data)).toString("hex");
const same = async (data, bytes, hash, what) => {
  if (data.byteLength !== bytes || (await sha256(data)) !== hash) throw new Error(what);
};

const out = {};
for (const [stem, f] of Object.entries(manifest.files)) {
  const served = readFileSync(join(dir, f.path));
  await same(served, f.bytes, f.sha256, `${f.path} is not the file the manifest lists`);
  const raw =
    f.encoding === "gzip"
      ? await new Response(
          new Blob([served]).stream().pipeThrough(new DecompressionStream("gzip")),
        ).arrayBuffer()
      : served;
  await same(raw, f.raw_bytes, f.raw_sha256, `${f.path} unpacks to something else`);
  out[stem] = await sha256(raw);
}
console.log(JSON.stringify(out));
