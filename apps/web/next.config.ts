import type { NextConfig } from "next";
import reactReplay from "./scripts/react-replay.cjs";

// Next.js dev (HMR / react-refresh) requires 'unsafe-eval', and localhost API
// calls are plain http — so the strict CSP only applies in production builds.
const isDev = process.env.NODE_ENV !== "production";
const apiOrigin = new URL(process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").origin;

// Local previews and auth come over http from other ports; production has neither.
const devOrigins = isDev
  ? ` ${apiOrigin} ${new URL(process.env.NEXT_PUBLIC_SUPABASE_URL ?? "http://localhost:54321").origin}`
  : "";

const contentSecurityPolicy = [
  "default-src 'self'",
  "base-uri 'self'",
  "object-src 'none'",
  "frame-ancestors 'none'",
  "form-action 'self'",
  `img-src 'self' data: blob: https:${devOrigins}`,
  `media-src 'self' blob: https:${devOrigins}`,
  "font-src 'self' data:",
  "style-src 'self' 'unsafe-inline'",
  `script-src 'self' 'unsafe-inline' ${isDev ? "'unsafe-eval' " : ""}https://js.stripe.com https://challenges.cloudflare.com https://*.posthog.com https://*.i.posthog.com`,
  `connect-src 'self' ${apiOrigin} https://*.supabase.co https://api.stripe.com https://challenges.cloudflare.com https://*.posthog.com https://*.i.posthog.com${devOrigins}`,
  "frame-src https://js.stripe.com https://hooks.stripe.com https://challenges.cloudflare.com",
  // upgrade-insecure-requests would rewrite http://localhost:8000 -> https and break local dev.
  ...(isDev ? [] : ["upgrade-insecure-requests"]),
].join("; ");

const config: NextConfig = {
  // All route metadata is static and inexpensive. Keeping it in <head>
  // preserves compatibility with HTML-only auditors, link unfurlers and
  // crawlers instead of relying on streamed metadata in the document body.
  htmlLimitedBots: /.*/,
  reactStrictMode: true,
  poweredByHeader: false,
  typedRoutes: true,
  // Three faults of the React inside Next, repaired until Next ships the React that has the repairs.
  webpack(built, { isServer }) {
    if (!isServer) built.module.rules.push(reactReplay.rule);
    return built;
  },
  async rewrites() {
    return [{ source: "/api/backend/:path*", destination: `${apiOrigin}/:path*` }];
  },
  async redirects() {
    // Links shared before the pictures moved to public/media/share still ask for this one.
    return [
      { source: "/opengraph-image", destination: "/media/share/clipfactory.jpg", permanent: true },
      { source: "/admin/:path*", destination: "/app/admin", permanent: false },
    ];
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=()" },
          { key: "Content-Security-Policy", value: contentSecurityPolicy },
        ],
      },
    ];
  },
};

export default config;
