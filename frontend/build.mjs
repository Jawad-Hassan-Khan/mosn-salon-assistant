// Builds the React front end into backend/app/static (no Node needed to RUN the app – only to rebuild it).
import { build } from "esbuild";
import { cpSync, mkdirSync, writeFileSync } from "node:fs";
const out = new URL("../backend/app/static/", import.meta.url).pathname;
mkdirSync(out + "assets", { recursive: true });
await build({
  entryPoints: ["src/App.jsx"], bundle: true, minify: true, sourcemap: false, format: "esm", target: ["es2020", "chrome90", "safari15", "firefox90"],
  outfile: out + "assets/app.js", loader: { ".js": "jsx", ".jsx": "jsx" }, jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "info",
});
await build({ entryPoints: ["src/styles.css"], bundle: true, minify: true, outfile: out + "assets/app.css", logLevel: "info" });
cpSync("public/icon.svg", out + "assets/icon.svg");
writeFileSync(out + "index.html", `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#b4507a"><meta name="apple-mobile-web-app-capable" content="yes">
<title>MOSN Nails – Salon Assistant</title>
<link rel="icon" href="/assets/icon.svg"><link rel="apple-touch-icon" href="/assets/icon.svg"><link rel="manifest" href="/manifest.webmanifest">
<link rel="stylesheet" href="/assets/app.css?v=${Date.now()}">
</head><body><div id="root"></div><noscript>Please enable JavaScript.</noscript>
<script type="module" src="/assets/app.js?v=${Date.now()}"></script></body></html>
`);
console.log("Built into", out);
