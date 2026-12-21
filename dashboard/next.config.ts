import type { NextConfig } from "next";

// Cache Components is off on purpose: every page is per-user, authenticated and
// reads live data, so there is nothing to prerender (see docs/DECISIONS.md, B4).
const nextConfig: NextConfig = {
  cacheComponents: false,
  experimental: { authInterrupts: true }, // forbidden() → a real 403 for team-only pages
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
