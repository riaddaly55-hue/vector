import { defineConfig, type Plugin } from "vitest/config";
import react from "@vitejs/plugin-react";
import { createRequire } from "node:module";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { MEDIAPIPE_LOGGER } from "./src/perception/telemetry";

/**
 * The on-device perception runtimes (ADR-0026) need same-origin files at stable paths: MediaPipe's WASM
 * loader, tesseract's worker and core, and the OCR language data. They come from the pinned npm packages and
 * are copied into `dist/perception/` (served in dev by the same middleware). Nothing is fetched from a CDN.
 */
function perceptionAssets(): Plugin {
  const req = createRequire(import.meta.url);
  // the package root: the directory of its entry point that holds its package.json (some packages do not
  // export "./package.json")
  const pkg = (name: string, from?: string) => {
    let d = dirname(req.resolve(name, from ? { paths: [from] } : undefined));
    while (!existsSync(join(d, "package.json")) && dirname(d) !== d) d = dirname(d);
    return d;
  };
  const mp = pkg("@mediapipe/tasks-vision");
  const tjs = pkg("tesseract.js");
  const core = pkg("tesseract.js-core", tjs);
  const files: Record<string, string> = {
    "perception/mediapipe/vision_wasm_internal.js": join(mp, "wasm/vision_wasm_internal.js"),
    "perception/mediapipe/vision_wasm_internal.wasm": join(mp, "wasm/vision_wasm_internal.wasm"),
    // the same runtime as an ES module: the hand tracker of the hologram runs in a module worker
    "perception/mediapipe/vision_wasm_module_internal.js": join(mp, "wasm/vision_wasm_module_internal.js"),
    "perception/mediapipe/vision_wasm_module_internal.wasm": join(mp, "wasm/vision_wasm_module_internal.wasm"),
    "perception/tesseract/worker.min.js": join(tjs, "dist/worker.min.js"),
    "perception/tesseract/tesseract-core-simd-lstm.wasm.js": join(core, "tesseract-core-simd-lstm.wasm.js"),
    "perception/tessdata/eng.traineddata.gz": join(pkg("@tesseract.js-data/eng"), "4.0.0_best_int/eng.traineddata.gz"),
    "perception/tessdata/ara.traineddata.gz": join(pkg("@tesseract.js-data/ara"), "4.0.0_best_int/ara.traineddata.gz"),
  };
  const type = (f: string) =>
    f.endsWith(".wasm") ? "application/wasm" : f.endsWith(".js") ? "text/javascript" : "application/octet-stream";
  return {
    name: "vector-perception-assets",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const key = ((req.url ?? "").split("?")[0] ?? "").replace(/^\//, "");
        const src = files[key];
        if (!src) return next();
        res.setHeader("Content-Type", type(key));
        res.end(readFileSync(src));
      });
    },
    generateBundle() {
      for (const [fileName, src] of Object.entries(files)) this.emitFile({ type: "asset", fileName, source: readFileSync(src) });
    },
  };
}

/**
 * MediaPipe's usage logger (odml.pa.googleapis.com) is disabled here, in dev and in builds; see
 * src/perception/telemetry.ts. The build fails if the code to disable is not found (e.g. after an upgrade).
 * The gateway's CSP (connect-src 'self') would also block the request; this removes it at the source.
 */
function noMediapipeTelemetry(): Plugin {
  return {
    name: "vector-no-mediapipe-telemetry",
    enforce: "pre",
    transform(code, id) {
      if (!/@mediapipe[\\/]tasks-vision[\\/]vision_bundle\.m?js/.test(id)) return null;
      let out = code;
      for (const [from, to] of MEDIAPIPE_LOGGER) {
        if (out.split(from).length !== 2) this.error(`MediaPipe usage logger not found in ${id}; review before upgrading`);
        out = out.replace(from, to);
      }
      return { code: out, map: null };
    },
  };
}

const backend = process.env.VECTOR_BACKEND ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react(), perceptionAssets(), noMediapipeTelemetry()],
  // workers are bundled on their own: the usage logger must be removed there too
  worker: { format: "es", plugins: () => [noMediapipeTelemetry()] },
  // not pre-bundled, so the telemetry transform above also applies in dev
  optimizeDeps: { exclude: ["@mediapipe/tasks-vision"] },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    // the list of names for commands is shared with the backend (src/components/shell/command.ts)
    fs: { allow: ["..", "../backend/src/vector/config"] },
    // Same-origin in the browser; the dev server forwards API + WebSocket traffic.
    proxy: {
      "/api": { target: backend, changeOrigin: false, ws: true },
    },
  },
  build: {
    outDir: "dist",
    target: "es2022",
    sourcemap: false,
    // The voice capture worklet must be a same-origin file: the gateway's CSP (script-src 'self') refuses
    // a data: URL module, so it is never inlined.
    assetsInlineLimit: (file) => (file.endsWith("pcm-worklet.js") ? false : undefined),
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
