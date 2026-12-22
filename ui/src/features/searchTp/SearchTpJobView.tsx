import { Eye, FolderOpen, X, FileSpreadsheet } from "lucide-react";
import { useState } from "react";
import { openSearchTpOutput, type SearchTpJob } from "./api";
import { SearchTpResultPreview } from "./SearchTpResultPreview";

export function SearchTpJobView({ job, error, onClose }: { job: SearchTpJob; error: string; onClose: () => void }) {
  const [showPreview, setShowPreview] = useState(false);
  const [openError, setOpenError] = useState("");
  const percent = job.total > 0 ? Math.round((job.completed / job.total) * 100) : 0;
  const complete = job.status === "done";
  const title = complete ? `Run Complete (${job.completed}/${job.total} GSTIN${job.total === 1 ? "" : "s"})` : "Search Taxpayer";
  async function openOutput(target: "file" | "folder") {
    setOpenError("");
    try {
      await openSearchTpOutput(job.jobId, target);
    } catch (cause) {
      setOpenError(cause instanceof Error ? cause.message : "Could not open the Search TP output.");
    }
  }
  if (showPreview && job.result) return <SearchTpResultPreview result={job.result} onBack={() => setShowPreview(false)} />;
  return (
    <div className="search-tp-job">
      <h3>{title}</h3>
      <div className="search-tp-progress"><div className="search-tp-progress__bar" style={{ width: `${percent}%` }} /></div>
      <div className="overview-modal__log search-tp-job__log">
        {job.messages.map((message, index) => <div key={`${message}-${index}`} className="overview-modal__log-line">{message}</div>)}
      </div>
      {complete && job.outputName ? <p className="search-tp-job__saved">File saved: {job.outputName}</p> : null}
      {error ? <div className="client-modal__error">{error}</div> : null}
      {openError ? <div className="client-modal__error" role="alert">{openError}</div> : null}
      {job.errors.length ? <div className="client-modal__error">{job.errors[0]}</div> : null}
      <div className="client-modal__actions search-tp-actions--right">
        {complete && job.outputPath ? (
          <>
            {job.result ? <button className="ghost-button" type="button" onClick={() => setShowPreview(true)}><Eye size={15} /> Preview</button> : null}
            <button className="ghost-button" type="button" onClick={() => void openOutput("file")}><FileSpreadsheet size={15} /> Open File</button>
            <button className="ghost-button" type="button" onClick={() => void openOutput("folder")}><FolderOpen size={15} /> Open Folder</button>
          </>
        ) : null}
        {job.status !== "running" ? <button className="pill-button" type="button" onClick={onClose}><X size={15} /> Close</button> : null}
      </div>
    </div>
  );
}
