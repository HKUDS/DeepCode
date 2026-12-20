// Verify the emitted URLs, including the GitHub Pages project prefix and heading IDs.
import { readFileSync, readdirSync } from "node:fs";
import { parse } from "parse5";

const base = (process.env.WEBSITE_BASE || "").replace(/\/+$/, "") + "/";
const origin = "https://preview.invalid";
const files = new Set(readdirSync("dist", { recursive: true }));
const pages = new Map();
const links = [];

function collect(node, page, ids) {
  for (const { name, value } of node.attrs ?? []) {
    if (name === "id") ids.add(value);
    if (name === "src" || name === "href" || name === "poster") links.push([page, value]);
  }
  for (const child of node.childNodes ?? []) collect(child, page, ids);
}

for (const path of files) {
  if (!path.endsWith(".html")) continue;
  const ids = new Set();
  pages.set(path, ids);
  const page = base + path.replace(/index\.html$/, "");
  collect(parse(readFileSync("dist/" + path, "utf8")), page, ids);
}

let checked = 0;
for (const [page, href] of links) {
  const url = new URL(href, origin + page);
  if (url.origin !== origin) continue;
  const path = decodeURIComponent(url.pathname);
  const file = path.slice(base.length) + (path.endsWith("/") ? "index.html" : "");
  const hash = decodeURIComponent(url.hash.slice(1));
  if (!path.startsWith(base) || !files.has(file) || (hash && pages.has(file) && !pages.get(file).has(hash))) {
    console.error(`Broken link in ${page}: ${href}`);
    process.exitCode = 1;
  }
  checked++;
}

for (const name of readdirSync("../docs/guide")) {
  if (!name.endsWith(".md")) continue;
  const path = "guide/" + (name === "README.md" ? "" : name.slice(0, -3) + "/") + "index.html";
  if (!pages.has(path)) throw new Error(`No page for ${name}`);
}
console.log(`Checked ${checked} local links and assets across ${pages.size} pages under ${base}`);
