import type { NextConfig } from "next"
import path from "path"

const nextConfig: NextConfig = {
  webpack: (config, { isServer }) => {
    // Only apply to client: avoid loading Next.js polyfill-module (Array.at, Object.fromEntries, etc.)
    // when targeting modern browsers. Reduces Legacy JavaScript in Lighthouse (~12 KiB).
    // See: https://github.com/vercel/next.js/discussions/64330
    if (!isServer) {
      config.resolve.alias = {
        ...config.resolve.alias,
        "../build/polyfills/polyfill-module": false,
        "next/dist/build/polyfills/polyfill-module": false,
      }
    }
    return config
  },
  // Monorepo: single lockfile at repo root; silence "multiple lockfiles" warning
  outputFileTracingRoot: path.join(__dirname, ".."),
  images: {
    remotePatterns: [
      {
        protocol: "https",
        hostname: "cdn.cloudflare.steamstatic.com",
      },
      {
        protocol: "https",
        hostname: "media.steampowered.com",
      },
      {
        protocol: "https",
        hostname: "avatars.steamstatic.com",
      },
      {
        protocol: "https",
        hostname: "images.igdb.com",
      },
    ],
  },
  experimental: {
    serverActions: {
      allowedOrigins: (process.env.ALLOWED_ORIGINS ?? "")
        .split(",")
        .map((o) => o.trim())
        .filter(Boolean),
    },
  },
}

export default nextConfig
