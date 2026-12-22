import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { IncomingMessage, ServerResponse } from "node:http";
import { defineConfig, type Plugin } from "vite";

const WEB = path.dirname(fileURLToPath(import.meta.url));
const DATA = path.join(WEB, "spike", "data");
const ORT_DIST = path.join(WEB, "node_modules", "onnxruntime-web", "dist");
// Self-hosted onnxruntime-web runtime: the CSP allows scripts only from 'self', so the module
// script must come from 'self'.
const ORT_FILES = ["ort-wasm-simd-threaded.asyncify.mjs", "ort-wasm-simd-threaded.asyncify.wasm"];

// Production-like CSP. Models load from the Hugging Face CDN, so its hosts are in connect-src only.
// The on-device answer models (answer.html, WebLLM) also fetch their compiled model library from
// raw.githubusercontent.com (mlc-ai/binary-mlc-llm-libs, commit-pinned in models.lock.json).
export const SPIKE_CSP = [
  "default-src 'self'",
  "script-src 'self' 'wasm-unsafe-eval'",
  "worker-src 'self'",
  "connect-src 'self' https://huggingface.co https://*.huggingface.co https://*.hf.co https://raw.githubusercontent.com",
  "img-src 'self' data:",
  "style-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "frame-ancestors 'none'",
].join("; ");

const TYPES: Record<string, string> = {
  ".json": "application/json",
  ".bin": "application/octet-stream",
  ".mjs": "text/javascript",
  ".wasm": "application/wasm",
};

function sendFile(res: ServerResponse, file: string): void {
  if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.statusCode = 404;
    res.end("not found");
    return;
  }
  res.setHeader("Content-Type", TYPES[path.extname(file)] ?? "application/octet-stream");
  res.setHeader("Cache-Control", "no-store");
  fs.createReadStream(file).pipe(res);
}

/**
 * Every response carries the CSP. Paths under /iso/ are the same files served with
 * COOP same-origin + COEP credentialless (same origin, so the model cache is shared).
 * /spike/data/ is the gitignored output of spike/prepare.py.
 */
function spikeMiddleware(
  dev: boolean,
): (req: IncomingMessage, res: ServerResponse, next: () => void) => void {
  return (req, res, next) => {
    let url = req.url ?? "/";
    if (url.startsWith("/iso/")) {
      url = url.slice(4);
      req.url = url;
      res.setHeader("Cross-Origin-Opener-Policy", "same-origin");
      res.setHeader("Cross-Origin-Embedder-Policy", "credentialless");
    }
    res.setHeader("Content-Security-Policy", SPIKE_CSP);
    const pathname = decodeURIComponent(url.split("?")[0]);
    if (pathname.startsWith("/spike/data/")) {
      return sendFile(res, path.join(DATA, path.basename(pathname)));
    }
    // The build copies the runtime into dist/spike/ort/; the dev server reads node_modules.
    if (dev && pathname.startsWith("/spike/ort/") && ORT_FILES.includes(path.basename(pathname))) {
      return sendFile(res, path.join(ORT_DIST, path.basename(pathname)));
    }
    next();
  };
}

function spikeServer(): Plugin {
  return {
    name: "inforce-spike-server",
    configureServer(server) {
      server.middlewares.use(spikeMiddleware(true));
    },
    configurePreviewServer(server) {
      server.middlewares.use(spikeMiddleware(false));
    },
    generateBundle() {
      for (const f of ORT_FILES) {
        this.emitFile({
          type: "asset",
          fileName: `spike/ort/${f}`,
          source: fs.readFileSync(path.join(ORT_DIST, f)),
        });
      }
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [spikeServer()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    target: "es2022",
    rollupOptions: {
      input: { spike: path.join(WEB, "spike", "index.html"), answer: path.join(WEB, "spike", "answer.html") },
    },
  },
  server: { fs: { allow: [path.join(WEB, "..")] } },
  preview: { port: 4173, strictPort: true },
});
