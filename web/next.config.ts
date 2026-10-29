import type { NextConfig } from "next";

// Where the FastAPI backend listens. The browser never talks to it directly: every
// /api/* request goes to this Next server, which forwards it. Same origin means no CORS,
// and it matches production, where Caddy serves both behind one host (HLD §3).
const apiUrl = process.env.API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // A self-contained server in .next/standalone for the production image (web/Dockerfile).
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
};

export default nextConfig;
