// These copies are generated. Edit docs/guide and assets at the repository root.
import { copyFile, mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join, posix } from "node:path";
import { fileURLToPath } from "node:url";

const site = dirname(dirname(fileURLToPath(import.meta.url)));
const root = dirname(site);
const source = join(root, "docs/guide");
const target = join(site, "src/content/docs/guide");
const publicDir = join(site, "public/deepcode");
const repo = "https://github.com/HKUDS/DeepCode";
const raw = "https://raw.githubusercontent.com/HKUDS/DeepCode/main/assets/readme/";
const base = (process.env.WEBSITE_BASE || "").replace(/\/+$/, "");
const names = (await readdir(source)).filter((name) => name.endsWith(".md")).sort();
if (!names.includes("README.md")) throw new Error("Missing guide index");

await mkdir(publicDir, { recursive: true });
await copyFile(join(root, "assets/logo.svg"), join(publicDir, "logo.svg"));
await copyFile(
  new URL("./LICENSE", import.meta.resolve("@fontsource-variable/manrope")),
  join(publicDir, "manrope-license.txt"),
);
const figures = new Set(["web-ui.png", "web-ui.zh.png", "deepcode-demo.jpg", "deepcode-demo.zh.jpg"]);

function transform(name, markdown) {
  const heading = markdown.match(/^# (.+)\n+/);
  if (!heading) throw new Error(`${name}: expected a leading "# Title" heading`);
  const index = name === "README.md";
  const front = ["---", `title: ${JSON.stringify(heading[1])}`];
  if (index) front.push('slug: "guide"');

  const body = markdown.slice(heading[0].length).replace(
    /\]\(([^\s)]+)\)/g, (link, href) => {
      if (href.startsWith(raw)) {
        const picture = href.slice(raw.length);
        if (!/^[\w.-]+\.png$/.test(picture)) throw new Error(`Unsupported figure: ${href}`);
        figures.add(picture);
        return `](${base}/deepcode/${picture})`;
      }
      if (/^(?:[a-z]+:|#|\/)/i.test(href)) return link;
      const [file, hash] = href.split("#");
      const fragment = hash ? "#" + hash : "";
      const path = posix.join("docs/guide", file);
      if (path.startsWith("docs/guide/") && path.endsWith(".md")) {
        const sibling = posix.basename(path);
        if (!names.includes(sibling)) throw new Error(`${name}: missing guide ${sibling}`);
        const slug = sibling === "README.md" ? "" : sibling.slice(0, -3) + "/";
        return `](${base}/guide/${slug}${fragment})`;
      }
      const kind = path.endsWith("/") ? "tree" : "blob";
      return `](${repo}/${kind}/main/${path}${fragment})`;
    }
  );
  return [...front, "---", "", body].join("\n");
}

await rm(target, { recursive: true, force: true });
await mkdir(target, { recursive: true });
for (const name of names) {
  const body = transform(name, await readFile(join(source, name), "utf8"));
  await writeFile(join(target, name === "README.md" ? "index.md" : name), body);
}
for (const figure of figures) {
  await copyFile(join(root, "assets/readme", figure), join(publicDir, figure));
}
console.log(`Synced ${names.length} guides and ${figures.size} figures`);
