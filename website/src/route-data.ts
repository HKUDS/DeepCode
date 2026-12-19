import { defineRouteMiddleware } from "@astrojs/starlight/route-data";

// The Chinese guide is a standalone tutorial, not a translation of every page.
export const onRequest = defineRouteMiddleware(({ locals }) => {
  const route = locals.starlightRoute;
  if (route.entry.id === "guide/zh") {
    route.lang = "zh-CN";
    route.entryMeta.lang = "zh-CN";
    route.siteTitleHref = import.meta.env.BASE_URL.replace(/\/?$/, "/zh/");
  }
});
