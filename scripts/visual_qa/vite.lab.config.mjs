// Static build of the dev-only QA pages (core-lab.html, core-gallery.html, core-perf.html, sheet-qa.html) so long fitting
// runs are not interrupted by dev-server hot reloads.
//   pnpm --dir frontend exec vite build --config ../scripts/visual_qa/vite.lab.config.mjs --outDir <dir>
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "../../frontend");
export default {
  root,
  build: {
    emptyOutDir: true,
    rollupOptions: { input: { lab: resolve(root, "core-lab.html"), gallery: resolve(root, "core-gallery.html"), perf: resolve(root, "core-perf.html"), sheet: resolve(root, "sheet-qa.html") } },
  },
};
