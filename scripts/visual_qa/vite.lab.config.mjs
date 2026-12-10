// Static build of the dev-only QA page (sheet-qa.html), so long QA runs are not interrupted by dev-server hot reloads.
//   pnpm --dir frontend exec vite build --config ../scripts/visual_qa/vite.lab.config.mjs --outDir <dir>
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "../../frontend");
export default {
  root,
  build: {
    emptyOutDir: true,
    rollupOptions: { input: { sheet: resolve(root, "sheet-qa.html") } },
  },
};
