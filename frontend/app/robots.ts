import type { MetadataRoute } from "next"

/**
 * Generates robots.txt for crawlers.
 * Allow public pages; disallow API routes and auth callbacks.
 */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/api/"],
    },
  }
}
