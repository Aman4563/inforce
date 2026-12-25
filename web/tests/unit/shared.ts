import { existsSync, readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import type { Reader } from "../../src/shared/bundle.ts";

const json = (url: URL) => JSON.parse(readFileSync(url, "utf8"));

/** The cases that the Python code and this app must both pass (tests/shared in the repository). */
export const readShared = (name: string) =>
  json(new URL(`../../../tests/shared/${name}.json`, import.meta.url));

/** What scripts/web_test_data.py wrote: data files, and what Python says of them. "corpus" is all
 * that is held; its data files are the app's own, and it is only on the machine that made them. */
export interface Made {
  bundle: string;
  python: {
    index_hash: string;
    results: number;
    groups: { nodes: string[]; days: string[]; sha256: string[] }[];
  };
}

export function made(name: "small" | "doubt" | "corpus"): Made | null {
  const folder = new URL(`../../.data/${name}/`, import.meta.url);
  const python = new URL("python.json", folder);
  if (!existsSync(python)) {
    if (name === "corpus") return null;
    throw new Error("run `uv run python scripts/web_test_data.py` first");
  }
  const bundle = name === "corpus" ? new URL("../../public/bundle/", import.meta.url) : new URL("bundle/", folder);
  return { bundle: fileURLToPath(bundle), python: json(python) };
}

/** Reads a folder as the browser reads the site's. */
export const folderReader =
  (folder: string): Reader =>
  async (path) => {
    const data = await readFile(`${folder}/${path}`);
    return data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer;
  };
