import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // Compression would hold the agent's answer back until it is complete.
  compress: false,
  // Hides the round Next.js button, which covers the message box on a phone.
  devIndicators: false,
  // The browser talks only to this site, which passes /api on to FastAPI.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
