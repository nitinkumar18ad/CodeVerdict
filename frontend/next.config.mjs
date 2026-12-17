export default {
  ...(process.env.REPOLENS_STANDALONE === "1" ? {output: "standalone"} : {}),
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
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination:
          (process.env.REPOLENS_API || "http://127.0.0.1:8000") +
          "/api/v1/:path*",
      },
    ];
  },
};
