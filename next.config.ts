import type { NextConfig } from "next";

const backend = (process.env.FASTAPI_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
const config: NextConfig = {
  devIndicators: false,
  skipMiddlewareUrlNormalize: true,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  },
};
export default config;
