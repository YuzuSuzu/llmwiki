/**
 * Feature Locator: HTMX 配布ファイルを static/js/ へコピーする build step。
 *
 * H-7 (T17): CDN (``unpkg.com``) 依存を排除するため、``htmx.org`` npm パッケージから
 * ``dist/htmx.min.js`` を ``src/feature_locator/web/static/js/htmx.min.js``
 * にコピーする。CI ``tailwind-build`` job は git diff --exit-code で
 * 成果物の drift を検知する。
 */
"use strict";

const fs = require("node:fs");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..");
const source = path.join(repoRoot, "node_modules", "htmx.org", "dist", "htmx.min.js");
const dest = path.join(
  repoRoot,
  "src",
  "feature_locator",
  "web",
  "static",
  "js",
  "htmx.min.js"
);

if (!fs.existsSync(source)) {
  console.error("[copy_htmx] source not found: " + source);
  process.exit(1);
}

fs.copyFileSync(source, dest);
console.log("[copy_htmx] copied " + source + " -> " + dest);
