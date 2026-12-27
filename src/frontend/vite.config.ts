import { defineConfig } from "vitest/config";

// Frontend tests live in the repo-level tests/frontend folder (spec §10.1).
const testsDir = "../../tests/frontend";

export default defineConfig({
  // Relative asset URLs: the app is served below the Ingress path, not at the site root.
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    // ECharts (tree-shaken: line chart + a few components) is most of the ~600 kB bundle.
    chunkSizeWarningLimit: 700,
  },
  server: {
    port: 5173,
    // The local backend (python -m wijv_frost) listens on its default port 8099.
    proxy: {
      "/api": "http://localhost:8099",
    },
  },
  test: {
    dir: testsDir,
    include: ["**/*.test.ts", "**/*.test.tsx"],
    environment: "node",
  },
});
