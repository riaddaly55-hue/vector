import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const backend = process.env.VECTOR_BACKEND ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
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
