import { readFileSync, readdirSync } from "node:fs";
import { resolve, join } from "node:path";

const root = resolve("dist-remote");
const forbidden = [
  "http://127.0.0.1:8765", "VITE_SIDECAR_TOKEN", "VITE_SIDECAR_URL",
  "/__fulminate/dev-runtime", "developmentSidecarToken",
];
if (process.env.FULMINATE_BUILD_TEST_CANARY) forbidden.push(process.env.FULMINATE_BUILD_TEST_CANARY);
let checked = 0;
function inspect(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const filename = join(directory, entry.name);
    if (entry.isDirectory()) inspect(filename);
    else if (/\.(?:js|html)$/.test(entry.name)) {
      const text = readFileSync(filename, "utf8");
      for (const marker of forbidden) {
        if (text.includes(marker)) throw new Error("Remote build contains a forbidden local-runtime value.");
      }
      checked += 1;
    }
  }
}
inspect(root);
if (!checked) throw new Error("Build the remote UI before verification.");
const manifest = JSON.parse(readFileSync(join(root, ".vite", "manifest.json"), "utf8"));
const entries = Object.values(manifest).filter((item) => item.isEntry);
if (entries.length !== 1 || entries[0].src !== "index.html") {
  throw new Error("The remote build must expose only its main browser entry.");
}
console.log(`Remote build verified: ${checked} browser files; no local runtime markers.`);
