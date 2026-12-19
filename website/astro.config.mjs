import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";

// Project pages are under /DeepCode on GitHub and / during local development.
const base = process.env.WEBSITE_BASE || "/";

export default defineConfig({
  site: "https://hkuds.github.io",
  base,
  integrations: [
    starlight({
      title: "DeepCode",
      description: "Set up DeepCode, work on a repository and check your results.",
      favicon: "/deepcode/logo.svg",
      logo: { src: "../assets/logo.svg" },
      routeMiddleware: "./src/route-data.ts",
      customCss: ["./src/styles/starlight-theme.css"],
      social: [
        { icon: "github", label: "GitHub", href: "https://github.com/HKUDS/DeepCode" },
      ],
      sidebar: [
        {
          label: "Get started",
          items: [
            { label: "Guide overview", slug: "guide" },
            "guide/getting-started",
            "guide/models",
          ],
        },
        {
          label: "Work on a project",
          items: [
            "guide/the-tui",
            { label: "Sessions and context", slug: "guide/sessions" },
            { label: "Skills and memory", slug: "guide/skills-and-memory" },
            { label: "Goals and automation", slug: "guide/goals-and-headless" },
            "guide/dictation",
          ],
        },
        {
          label: "Reference",
          items: ["guide/configuration", "guide/security", "guide/troubleshooting"],
        },
        { label: "中文使用指南", slug: "guide/zh" },
      ],
    }),
  ],
});
