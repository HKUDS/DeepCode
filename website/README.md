# DeepCode website

The Astro site serves the [English homepage](https://hkuds.github.io/DeepCode/),
[Chinese homepage](https://hkuds.github.io/DeepCode/zh/), and
[Starlight guides](https://hkuds.github.io/DeepCode/guide/).

## Preview a change

Use Node.js 22.12+ and npm. Run these commands from the repository root.

```console
cd website
npm ci
npm run dev
```

Open the URL printed by Astro. Use `npm run build` and `npm run preview`
to test the static site, including search. To reproduce the GitHub Pages
project prefix in a POSIX shell, use the same base for both commands.

```console
WEBSITE_BASE=/DeepCode npm run build
WEBSITE_BASE=/DeepCode npm run preview
```

### Check the homepage with and without JavaScript

Try both languages at a narrow width (390 px) and a desktop width.

- Disable JavaScript and reload. Follow **Quick start** in the navigation
  and expand each step. The commands should be readable, and the copy and
  theme buttons should be hidden.
- Enable JavaScript and serve the built site with the response header
  `Content-Security-Policy: script-src 'self'` to block inline scripts.
  Check that the same links and commands are still available.
- Remove the policy and reload. On narrow screens, open the menu and follow
  **Quick start**. Verify that copying a command and switching themes work.

## Where to edit

| Change | Source |
|---|---|
| English and Chinese homepages | [Home.astro](src/components/Home.astro), shared by `/` and `/zh/` |
| Product version in the header | [Core version](../core/version.py) |
| Guide text | [Guide Markdown](../docs/guide/) |
| Navigation and search | [Starlight configuration](astro.config.mjs) |
| Shared colors and fonts | [Brand styles](src/styles/brand.css) |
| Circuit mark and product screenshots | [Logo](../assets/logo.svg) and [README visuals](../assets/readme/README.md) |

The dev and build scripts run [sync-guides.mjs](scripts/sync-guides.mjs).
It copies guides and figures, adds frontmatter, maps guide links to site
routes and sends other repository links to GitHub. After editing the
source guides or figures during a dev session, run `npm run sync` again.
The generated copies in `src/content/docs/guide/` and `public/deepcode/`
are ignored by Git.

Give each new guide a single leading H1, link it from the guide index and
add its slug to the sidebar. Keep links relative in Markdown so readers
can follow them on GitHub as well.

## Build and deploy

`npm run build` generates `dist/` and runs [check-site.mjs](scripts/check-site.mjs).
The check verifies generated pages, internal links, heading fragments and
local assets. It does not contact third-party sites.

The [Pages workflow](../.github/workflows/deploy-website.yml) builds with
`WEBSITE_BASE=/DeepCode` on relevant pushes to `main`. It also supports a
manual run. Local previews do not change the public site.
