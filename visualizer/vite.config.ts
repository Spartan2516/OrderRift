import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    // The Python package serves these files, so build straight into it.
    outDir: "../src/orderrift/web",
    emptyOutDir: true,
    // The bundle contains React, so its license text must ship with it.
    license: { fileName: "third-party-licenses.md" },
  },
  server: {
    proxy: {
      // `npm run dev` expects `orderrift ui --no-browser` to be running.
      "/api": {
        target: "http://127.0.0.1:8765",
        changeOrigin: true,
        // The Python server only accepts its own origin. This applies to the dev proxy alone.
        configure: (proxy) => proxy.on("proxyReq", (request) => request.removeHeader("origin")),
      },
    },
  },
});
