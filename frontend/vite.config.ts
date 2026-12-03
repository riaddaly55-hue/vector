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
    // The three.js Energy Core chunk (~500 kB, 127 kB gzip) is lazy-loaded after first paint.
    chunkSizeWarningLimit: 560,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
