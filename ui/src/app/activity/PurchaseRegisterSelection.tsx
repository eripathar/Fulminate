import { useRef, useState } from "react";
import { requestFormData } from "../../api/client";
import { FileSelector } from "../../shared/components/FileSelector";

const EXTENSIONS = [".xlsx", ".xls", ".csv"];

export function PurchaseRegisterSelection({ taskId, refresh }: { taskId: string; refresh: () => void }) {
  const [error, setError] = useState("");
  const [status, setStatus] = useState<"ready" | "uploading" | "attached">("ready");
  const submitting = useRef(false);

  async function uploadRegister(files: File[]) {
    if (submitting.current) return;
    if (files.length !== 1) {
      setError("Choose one purchase register.");
      return;
    }
    submitting.current = true;
    setStatus("uploading");
    const form = new FormData();
    form.set("task_id", taskId);
    form.set("file", files[0]);
    try {
      await requestFormData("/api/tools/processing/purchase-register", form, { method: "POST" });
    } catch (cause) {
      setError(cause instanceof Error && cause.message ? cause.message : "Could not upload the register. Choose the file again to retry.");
      submitting.current = false;
      setStatus("ready");
      return;
    }
    setStatus("attached");
    refresh();
  }

  return (
    <div className="activity-register-selection">
      {status !== "attached" ? (
        <FileSelector
          ariaLabel="Purchase register (Excel or CSV)"
          accept={EXTENSIONS.join(",")}
          allowedExtensions={EXTENSIONS}
          files={[]}
          placeholder="Choose an Excel or CSV register"
          loading={status === "uploading"}
          browseLoadingLabel="Uploading…"
          allowRemove={false}
          onRemoveFile={() => undefined}
          onError={setError}
          onUploadFiles={uploadRegister}
        />
      ) : null}
      <span role="status">
        {status === "uploading" ? "Uploading purchase register…" : status === "attached" ? "Purchase register attached." : ""}
      </span>
      {error ? <p className="activity-action-error" role="alert">{error}</p> : null}
    </div>
  );
}
