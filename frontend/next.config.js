// File names in public/fonts hold a content hash (src/lib/fonts.css).
const FONT_CACHE = {
  source: '/fonts/:file*',
  headers: [{ key: 'Cache-Control', value: 'public, max-age=31536000, immutable' }],
};

/** @type {import('next').NextConfig} */
const nextConfig = {
  async headers() {
    return [FONT_CACHE];
  },
  reactStrictMode: true,
  output: 'standalone',
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || '',
    NEXT_PUBLIC_STRATEGY_URL: process.env.NEXT_PUBLIC_STRATEGY_URL || '',
    NEXT_PUBLIC_WS_URL: process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8081/ws',
  },
  async rewrites() {
    const backendUrl = process.env.BACKEND_URL || 'http://backend:8080';
    return [
      {
        source: '/api/:path*',
        destination: `${backendUrl}/api/:path*`,
      },
      {
        // Strategy calls go through the Go backend, which validates the
        // session and injects the server-side AUTH_TOKEN (never the browser).
        source: '/strategy-api/:path*',
        destination: `${backendUrl}/strategy-api/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
