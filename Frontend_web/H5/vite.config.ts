import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import twin3d from "./twin3d.plugin.js";

export default defineConfig(({ mode }) => ({
  // GitHub Pages 子路径部署时由 CI 注入 VITE_BASE_PATH（如 /bayhack-security/h5/）
  base: loadEnv(mode, ".", "VITE_").VITE_BASE_PATH || "/",
  // twin3d: the station twin page from <repo>/3D_generation, same-origin at /twin3d/.
  plugins: [react(), twin3d()],
  // Backend paths are same-origin /api/v1; the dev server proxies them.
  server: {
    host: true,
    proxy: {
      "/api": {
        target: loadEnv(mode, ".").VITE_API_BASE || "http://127.0.0.1:18000",
        changeOrigin: true,
        configure(proxy) {
          // Propagate "停止" even while the model is still preparing its first event.
          proxy.on("proxyReq", (upstream, request, response) => {
            if (!request.url?.endsWith("/chat")) return;
            response.once("close", () => {
              if (!response.writableEnded) upstream.destroy();
            });
          });
        },
      },
    },
  },
}));
