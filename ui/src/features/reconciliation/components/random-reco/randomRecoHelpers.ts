import { pickPurchaseRecoFile } from "../../../../lib/native";
import type { UploadedInputFile } from "../../purchaseRecoRecords";
import { createRandomRecoTemplate, selectExistingRandomRecoInput } from "../../randomRecoApi";

export async function browseRandomRecoSource(payload: {
  defaultDownloadDir: string;
  gstinFolder: string;
  title: string;
}): Promise<UploadedInputFile | null> {
  const normalizedBaseDir = String(payload.defaultDownloadDir || "").replace(/[\\/]+$/, "");
  const defaultPath = `${normalizedBaseDir}\\${payload.gstinFolder}\\Imports`;
  const selectedPath = await pickPurchaseRecoFile(defaultPath, payload.title);
  if (!selectedPath) {
    return null;
  }
  return selectExistingRandomRecoInput({
    baseDir: payload.defaultDownloadDir,
    gstinFolder: payload.gstinFolder,
    path: String(selectedPath),
  });
}

export async function createRandomRecoTemplateFile(payload: {
  defaultDownloadDir: string;
  gstinFolder: string;
  templateName: string;
}): Promise<UploadedInputFile> {
  return createRandomRecoTemplate({
    baseDir: payload.defaultDownloadDir,
    gstinFolder: payload.gstinFolder,
    templateName: payload.templateName,
  });
}
