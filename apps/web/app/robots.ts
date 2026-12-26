import type { MetadataRoute } from "next";
import { SITE } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        // /login is not listed: a search engine has to open it to read that it must stay out of the results.
        disallow: ["/app$", "/app/", "/app?", "/admin", "/auth", "/api", "/preview"],
      },
    ],
    sitemap: `${SITE.url}/sitemap.xml`,
    host: SITE.url,
  };
}
