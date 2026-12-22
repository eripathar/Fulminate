import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const runtime = "virtual:fulminate-dev-runtime";

export default defineConfig({
  base: "./",
  publicDir: false,
  build: { outDir: "dist-reco", rollupOptions: { input: "reco.html" } },
  plugins: [
    react(),
    {
      name: "reco-runtime",
      resolveId(id) {
        if (id === runtime) return "\0" + runtime;
      },
      load(id) {
        if (id === "\0" + runtime) {
          return "export const remoteBrowserRuntime = false, scopedRemoteRuntime = false, developmentSidecarToken = '';";
        }
      },
    },
  ],
});
