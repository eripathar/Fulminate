import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  publicDir: false,
  build: {
    outDir: fileURLToPath(new URL("../windows/first-time-setup/dist", import.meta.url)),
    emptyOutDir: true,
    modulePreload: false,
    rollupOptions: {
      input: fileURLToPath(new URL("./first-time-setup.html", import.meta.url)),
    },
  },
});
