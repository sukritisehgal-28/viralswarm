import type { NextConfig } from "next";

// Built to plain files. The Python API serves them, so there is one service and one address.
const config: NextConfig = { output: "export", images: { unoptimized: true } };
export default config;
