/**
 * Serves pinned model files from `.models/` (written and sha256-checked by `inforce models fetch`)
 * — each retrieval role's pinned file, its WebGPU file and its variants; never the WebLLM roles —
 * in place of huggingface.co, through Playwright request routing, so a re-measure downloads
 * nothing. Model load time is not a gate metric; the network path was exercised by the first
 * measurement and can be chosen again with SPIKE_MODELS=network.
 *
 * Only files named in models.lock.json (pinned files and variant ONNX files) are served. Any
 * other file under a pinned revision gets a 404, as the Hub gives for a file that does not exist
 * (Transformers.js probes `onnx/<name>.onnx` for the ColBERT repo, whose files sit at the root).
 *
 * One exception, recorded in `unpinned_probes`: Transformers.js 4.3.2 checks that
 * tokenizer_config.json exists with a one-byte range request at revision "main", ignoring the
 * revision it was given (get_tokenizer_files), and then loads the files at the pinned revision.
 * Such a one-byte probe for a pinned file is answered from the pinned revision; any other request
 * for an unpinned revision gets a 404 and is recorded in `not_in_lock`.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { BrowserContext, Route } from "@playwright/test";

type LockEntry = {
  repo: string;
  revision: string;
  files: Record<string, string>;
  dtype: string;
  source?: string;
  webgpu?: { dtype: string; onnx: string; sha256: string; requires: string[] };
  variants?: Record<string, { onnx: string; sha256: string }>;
};
export type Lock = Record<string, LockEntry>;

/** Roles whose files the repo pins and serves: not the on-device answer models (WebLLM). */
export const retrievalEntries = (lock: Lock): LockEntry[] => Object.values(lock).filter((e) => e.source !== "webllm");

export interface DiskStats {
  served: number;
  bytes: number;
  not_in_lock: string[];
  sha_mismatch: string[];
  unpinned_probes: string[];
}

/** Pinned files of every retrieval role: `${repo}@${revision}` -> path -> sha256 (the WebGPU file
 * always, variants optional). */
function pinned(lock: Lock, withVariants: boolean): Map<string, Map<string, string>> {
  const out = new Map<string, Map<string, string>>();
  for (const e of retrievalEntries(lock)) {
    const files = new Map(Object.entries(e.files));
    if (e.webgpu) files.set(e.webgpu.onnx, e.webgpu.sha256);
    if (withVariants) for (const v of Object.values(e.variants ?? {})) files.set(v.onnx, v.sha256);
    out.set(`${e.repo}@${e.revision}`, files);
  }
  return out;
}

/** Throws, naming the fetch command, if a file needed for the run is not on disk. */
export function checkModelsOnDisk(lock: Lock, modelsDir: string, withVariants: boolean): void {
  const missing: string[] = [];
  for (const [key, files] of pinned(lock, withVariants)) {
    const [repo, rev] = key.split("@");
    for (const f of files.keys()) if (!fs.existsSync(path.join(modelsDir, repo, rev, f))) missing.push(`${repo}@${rev.slice(0, 8)}/${f}`);
  }
  if (missing.length) {
    throw new Error(
      `model files missing from ${modelsDir}: ${missing.join(", ")}. ` +
        `Run \`uv run inforce models fetch${withVariants ? " --variants" : ""}\`, or set SPIKE_MODELS=network.`,
    );
  }
}

const HUB = /^\/([^/]+\/[^/]+)\/resolve\/([^/]+)\/(.+)$/;

export async function serveModelsFromDisk(context: BrowserContext, lock: Lock, modelsDir: string, stats: DiskStats): Promise<void> {
  const files = pinned(lock, true);
  const revisionOf = new Map(retrievalEntries(lock).map((e) => [e.repo, e.revision]));
  const verified = new Set<string>();
  const cors = {
    "access-control-allow-origin": "*",
    "access-control-expose-headers": "Content-Length, Content-Range, ETag, Accept-Ranges",
    "cross-origin-resource-policy": "cross-origin",
  };
  await context.route("https://huggingface.co/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const m = HUB.exec(url.pathname.replace(/\/{2,}/g, "/"));
    const range = /^bytes=(\d+)-(\d*)$/.exec(route.request().headers()["range"] ?? "");
    if (m && !files.has(`${m[1]}@${decodeURIComponent(m[2])}`) && revisionOf.has(m[1]) && range?.[1] === "0" && range[2] === "0") {
      stats.unpinned_probes.push(url.href);
      m[2] = revisionOf.get(m[1])!; // existence probe only: answer it from the pinned revision
    }
    const want = m ? files.get(`${m[1]}@${decodeURIComponent(m[2])}`) : undefined;
    const sha = want?.get(m![3]);
    if (!m || !want || !sha) {
      stats.not_in_lock.push(url.href);
      await route.fulfill({ status: 404, headers: cors, body: "not in models.lock.json" });
      return;
    }
    const file = path.join(modelsDir, m[1], decodeURIComponent(m[2]), m[3]);
    const body = fs.readFileSync(file);
    if (!verified.has(file)) {
      const got = crypto.createHash("sha256").update(body).digest("hex");
      if (got !== sha) {
        stats.sha_mismatch.push(file);
        await route.fulfill({ status: 500, headers: cors, body: "sha256 does not match models.lock.json" });
        return;
      }
      verified.add(file);
    }
    const headers: Record<string, string> = {
      ...cors,
      "content-type": file.endsWith(".json") ? "application/json" : "application/octet-stream",
      "accept-ranges": "bytes",
      etag: `"${sha}"`,
    };
    if (range) {
      const start = Number(range[1]);
      const end = Math.min(range[2] ? Number(range[2]) : body.length - 1, body.length - 1);
      const part = body.subarray(start, end + 1);
      stats.served++;
      stats.bytes += part.length;
      await route.fulfill({
        status: 206,
        headers: { ...headers, "content-range": `bytes ${start}-${end}/${body.length}`, "content-length": String(part.length) },
        body: part,
      });
      return;
    }
    stats.served++;
    stats.bytes += body.length;
    await route.fulfill({ status: 200, headers: { ...headers, "content-length": String(body.length) }, body });
  });
}
