import { requestJson } from "../api/client";

export async function openOutputPath(path: string, baseDir: string, { selectFile = false } = {}): Promise<void> {
  const endpoint = selectFile ? "/api/reco/open-path?select_file=true" : "/api/reco/open-path";
  await requestJson(endpoint, {
    method: "POST",
    body: JSON.stringify({
      path,
      base_dir: baseDir,
    }),
  });
}

export async function openOutputFolder(path: string, baseDir: string): Promise<void> {
  if (!path.trim()) {
    throw new Error("Output folder is not available.");
  }
  await openOutputPath(path, baseDir, { selectFile: true });
}
