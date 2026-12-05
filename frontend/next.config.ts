import type { NextConfig } from "next";

// If BACKEND_URL is set at build time, /api/* is forwarded to it, so the browser only ever talks to this site.
// Use that with NEXT_PUBLIC_API_URL="" when the frontend and API live on different domains (for example a phone
// installing the app from Vercel while the API runs on Render): the session cookie then stays first-party,
// which iPhones require.
const backend = process.env.BACKEND_URL?.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  compress: false, // compression buffers server-sent events, which would stall streaming answers
  // The built-in proxy gives up after 30 s by default; ensembles with a strong model can take longer.
  experimental: { proxyTimeout: 300_000 },
  async rewrites() {
    return backend ? [{ source: "/api/:path*", destination: `${backend}/api/:path*` }] : [];
  },
  async headers() {
    return [{ source: "/sw.js", headers: [{ key: "Cache-Control", value: "no-cache" }, { key: "Service-Worker-Allowed", value: "/" }] }];
  },
};

export default nextConfig;
