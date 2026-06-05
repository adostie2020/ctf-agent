import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Pin the workspace root to this dir; several lockfiles exist up the tree.
  turbopack: {
    root: path.resolve(__dirname),
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${process.env.AGENT_URL || "http://localhost:8000"}/:path*`,
      },
    ];
  },
};

export default nextConfig;
