export default {
  devIndicators: false,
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
