export default {
  ...(process.env.CODEVERDICT_STANDALONE === "1" ? {output: "standalone"} : {}),
  serverExternalPackages: ["@vercel/sandbox"],
  outputFileTracingIncludes: {
    "/api/v1/**": ["./sandbox-runtime.tgz"],
    "/api/v1/maintenance": ["./sandbox-runtime.tgz", "./scripts/backup.sh"],
  },
  devIndicators: false,
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        {key: "X-Content-Type-Options", value: "nosniff"},
        {key: "X-Frame-Options", value: "DENY"},
        {key: "Referrer-Policy", value: "no-referrer"},
        {key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()"},
        {key: "Content-Security-Policy", value: "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"},
      ],
    }];
  },
  poweredByHeader: false,
};
