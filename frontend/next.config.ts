import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // Writing an answer redraws the page many times a second. The compiler makes React redraw only
  // the parts that changed, not every card in the conversation.
  reactCompiler: true,
  // Hides the round Next.js button, which covers the message box on a phone.
  devIndicators: false,
  // The browser talks only to this site, which passes /api on to FastAPI.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
