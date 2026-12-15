# DeepCode website

The project site: a hand-crafted landing at `/` and the teaching guides
under `/guide/`, built with Astro + Starlight.

```console
cd website
npm install
npm run dev        # local dev server
npm run build      # static site → dist/
```

The guide pages are **not** authored here. `scripts/sync-guides.mjs` copies
`../docs/guide/*.md` (the single source of truth) into
`src/content/docs/guide/` on every dev/build run, adding frontmatter and
rewriting repo-relative links for the web. Edit the guides in `docs/guide/`;
edit the landing in `src/pages/index.astro`.

Deploy: any static host serves `dist/` — Cloudflare Pages (build command
`npm run build`, output `dist`, root directory `website`) or GitHub Pages.

## Check the landing page animations

Run `npm run build` and `npm run preview` from `website/`. Open the preview
in a browser and check the landing page in each mode:

- Disable JavaScript and reload. The terminal transcript should be readable
  immediately. Follow **Quickstart** and verify the install commands are visible.
- Enable JavaScript and reload with the default motion preference. The terminal
  should replay line by line, and the sections should appear as you scroll.
- With reduced motion enabled, reload. The transcript and sections should be
  visible without waiting for animation.
