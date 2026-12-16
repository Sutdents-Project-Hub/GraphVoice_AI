import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  // Only this non-secret switch is inlined. Hosted builds always use /api.
  env: {
    NEXT_PUBLIC_GRAPHVOICE_MODE: !process.env.VERCEL && process.env.GRAPHVOICE_LOCAL_DEV === "1"
      ? "local" : "hosted",
  },
  ...(process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1"
    ? { output: "export" as const, images: { unoptimized: true } }
    : { cacheComponents: true, partialPrefetching: true }),
};

export default nextConfig;
