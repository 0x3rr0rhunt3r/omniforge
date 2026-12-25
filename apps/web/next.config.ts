import type { NextConfig } from "next";

const isProd = process.env.NODE_ENV === "production";
const rawApiBase = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").trim().replace(/\/$/, "");

function apiConnectOrigin(): string {
  if (!rawApiBase) return "";
  try {
    return new URL(rawApiBase).origin;
  } catch {
    return "";
  }
}

function buildCsp(): string {
  const apiOrigin = apiConnectOrigin();
  const connectSources = ["'self'"];
  if (apiOrigin) connectSources.push(apiOrigin);
  if (!isProd) {
    connectSources.push("http://localhost:8000", "ws://localhost:3000", "ws://127.0.0.1:3000");
  }

  const directives = [
    "default-src 'self'",
    isProd
      ? "script-src 'self' 'unsafe-inline'"
      : "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src ${Array.from(new Set(connectSources)).join(" ")}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];

  if (isProd && (!apiOrigin || apiOrigin.startsWith("https://"))) {
    directives.push("upgrade-insecure-requests");
  }

  return directives.join("; ");
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Required for the slim production image in infra/docker/web.Dockerfile.
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    const securityHeaders = [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "no-referrer" },
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      {
        key: "Permissions-Policy",
        value: "geolocation=(), microphone=(), camera=(), payment=(), usb=()",
      },
      { key: "Content-Security-Policy", value: buildCsp() },
      ...(isProd
        ? [
            {
              key: "Strict-Transport-Security",
              value: "max-age=31536000; includeSubDomains",
            },
          ]
        : []),
    ];

    return [
      {
        source: "/(.*)",
        headers: securityHeaders,
      },
    ];
  },
};

export default nextConfig;
