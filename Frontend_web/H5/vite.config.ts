import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import twin3d from "./twin3d.plugin.js";

declare const process: { env: Record<string, string | undefined> };

// Backend base URL for real mode; leave unset while running on mock data.
const apiTarget = process.env.VITE_API_BASE || "http://127.0.0.1:8000";

export default defineConfig({
  // twin3d: the station twin page from <repo>/3D_generation, same-origin at /twin3d/.
  plugins: [react(), twin3d()],
  // Backend paths are same-origin /api/v1; the dev server proxies them.
  server: {
    host: true,
    proxy: {
      "/api": { target: apiTarget, changeOrigin: true },
    },
  },
});
