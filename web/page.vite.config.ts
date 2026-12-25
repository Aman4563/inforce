// Builds and serves the page (index.html). The browser spike has its own settings, vite.config.ts.
//
// The page is built for one set of data files (web/src/shared/bundle.ts) and carries its hash. That
// is the one in bundle.lock.json, so a change of the data shows up in review. The tests build with
// other files, and say which with INFORCE_BUNDLE (a folder), INFORCE_BUNDLE_HASH and INFORCE_DIST.
import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { type Plugin, defineConfig } from "vite";

const WEB = path.dirname(fileURLToPath(import.meta.url));
const read = (file: string) => JSON.parse(fs.readFileSync(path.join(WEB, file), "utf8"));
const FILES = process.env.INFORCE_BUNDLE ?? path.join(WEB, "public", "bundle");
const EXPECTED: string = process.env.INFORCE_BUNDLE_HASH ?? read("bundle.lock.json").index_hash;
/** What the page reads. The others are for searching by a question, and are not published with it. */
const PAGE_FILES = ["docs", "stubs", "refs", "graph", "timeline"];
const FONTS = ["hanken-grotesk", "red-hat-mono"];

interface Rule {
  source: string;
  headers: { key: string; value: string }[];
}
const RULES: Rule[] = read("vercel.json").headers;

/** The headers that the host sends with a path, so that a preview is as strict as the site. */
export function headersOf(url: string): Record<string, string> {
  const own = RULES.filter((r) => new RegExp(`^${r.source}$`).test(url));
  return Object.fromEntries(own.flatMap((r) => r.headers.map((h) => [h.key, h.value])));
}

function dataFiles(): string[] {
  const file = path.join(FILES, "manifest.json");
  if (!fs.existsSync(file)) throw new Error(`there is no ${file}: run \`inforce bundle build\``);
  const manifest = JSON.parse(fs.readFileSync(file, "utf8"));
  if (manifest.index_hash !== EXPECTED) {
    throw new Error(
      `the data files are ${manifest.index_hash}, and the page is for ${EXPECTED}. If they are meant ` +
        "to change, compare the statuses (scripts/web_test_data.py) and put the hash in bundle.lock.json",
    );
  }
  return ["manifest.json", ...PAGE_FILES.map((stem) => manifest.files[stem].path as string)];
}

function site(): Plugin {
  const answer = (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    const name = /^\/bundle\/([^/?]+)$/.exec(req.url ?? "")?.[1];
    if (name === undefined || !dataFiles().includes(name)) return next();
    res.setHeader("Content-Type", "application/json");
    fs.createReadStream(path.join(FILES, name)).pipe(res);
  };
  return {
    name: "inforce-page",
    buildStart() {
      dataFiles();
    },
    generateBundle() {
      for (const name of dataFiles()) {
        this.emitFile({ type: "asset", fileName: `bundle/${name}`, source: fs.readFileSync(path.join(FILES, name)) });
      }
      for (const font of FONTS) {
        const licence = path.join(WEB, "node_modules", "@fontsource-variable", font, "LICENSE");
        this.emitFile({ type: "asset", fileName: `fonts/${font}-license.txt`, source: fs.readFileSync(licence) });
      }
    },
    configureServer(server) {
      server.middlewares.use(answer);
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = (req.url ?? "/").split("?")[0]!;
        for (const [key, value] of Object.entries(headersOf(url))) res.setHeader(key, value);
        next();
      });
    },
  };
}

export default defineConfig({
  root: WEB,
  publicDir: false,
  plugins: [site()],
  define: { __BUNDLE_HASH__: JSON.stringify(EXPECTED) },
  build: {
    outDir: process.env.INFORCE_DIST ?? "dist",
    emptyOutDir: true,
    target: "es2022",
    assetsInlineLimit: 0, // the policy allows no data: addresses
    modulePreload: { polyfill: false },
    rollupOptions: { input: path.join(WEB, "index.html") },
  },
});
