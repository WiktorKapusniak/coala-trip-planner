import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
const direct = process.env.NEXT_PUBLIC_API_URL;

// Without it the website would go live and look for the server on the visitor's own computer.
if (process.env.VERCEL && !/^https:\/\/[^/]+$/.test(direct ?? "")) {
  throw new Error("Set NEXT_PUBLIC_API_URL in Vercel, like https://coala-api.onrender.com");
}

const nextConfig: NextConfig = {
  // Writing an answer redraws the page many times a second. The compiler makes React redraw only
  // the parts that changed, not every card in the conversation.
  reactCompiler: true,
  // Hides the round Next.js button, which covers the message box on a phone.
  devIndicators: false,
  // On your own computer the browser talks only to this site, which passes /api on to FastAPI.
  // On the internet it asks FastAPI directly: Vercel cuts what it passes on after 120 seconds, and
  // an answer of the agent can take longer.
  async rewrites() {
    if (direct) return [];
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
