import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  experimental: {
    // `@phosphor-icons/react` is a ~9,000-icon barrel and is not on Next's
    // default optimize list (`lucide-react` is). Every client component here
    // imports from that barrel, so without this each one pulls the whole
    // module graph in development and leans entirely on production
    // tree-shaking. Rewriting the imports to per-icon paths would achieve
    // the same thing by hand, twenty files at a time, and drift.
    optimizePackageImports: ["@phosphor-icons/react"],
  },
};

export default nextConfig;
