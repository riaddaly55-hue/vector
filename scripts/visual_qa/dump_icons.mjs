// Render every icon component of the app to static SVG markup (JSON), for fit_icons.cjs.
//   node scripts/visual_qa/dump_icons.mjs <out.json>
import { createRequire } from "module";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../frontend");
const require = createRequire(path.join(root, "package.json"));
const { createServer } = await import(require.resolve("vite"));
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const server = await createServer({ root, logLevel: "error", server: { middlewareMode: true }, appType: "custom" });
const mod = await server.ssrLoadModule("/src/components/icons.tsx");
const out = {};
for (const [name, C] of Object.entries(mod)) if (name.startsWith("Icon")) out[name] = renderToStaticMarkup(React.createElement(C, { size: 24 }));
await server.close();
fs.writeFileSync(process.argv[2], JSON.stringify(out, null, 1));
console.log(Object.keys(out).length, "icons");
