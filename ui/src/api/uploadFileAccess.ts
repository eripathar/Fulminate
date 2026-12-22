const FILE_IN_USE_MESSAGE = "The file is currently in use. Close it and try again.";

export async function checkUploadFile(file: Blob): Promise<void> {
  try {
    await file.slice(0, 1).arrayBuffer();
  } catch (error) {
    if (error instanceof DOMException && error.name === "NotReadableError") {
      throw new Error(FILE_IN_USE_MESSAGE);
    }
    throw error;
  }
}

export async function checkUploadForm(form: FormData): Promise<void> {
  for (const value of form.values()) {
    if (typeof value !== "string") await checkUploadFile(value);
  }
}
