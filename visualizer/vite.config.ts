import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { pyodideRuntime, RUNTIME_DIR } from "./pyodide-runtime.ts";

// The default build is served by `orderrift ui`. The hosted build is a static site that runs the
// Python engine in the visitor's browser.
export default defineConfig(({ mode }) => {
  const hosted = mode === "hosted";
  return {
    // Relative, because the hosted site is not at the root of its domain.
    base: hosted ? "./" : "/",
    plugins: [react(), hosted && pyodideRuntime()],
    define: { __RUNTIME_DIR__: JSON.stringify(RUNTIME_DIR) },
    worker: { format: "es" },
    build: {
      // The Python package serves these files, so build straight into it.
      outDir: hosted ? "dist" : "../src/orderrift/web",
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
  };
});
