import { useEffect, useRef, useState } from "react";
import { requestFormData, requestJson } from "../../../../api/client";
import { isRemoteBrowser } from "../../../../api/runtimeMode";
import { resolveRemoteCustomer } from "../../../../api/remoteCustomer";
import { registerProcessingResponse } from "../../../../api/remoteProcessingInputs";
import { uploadBooksRecoInput } from "../../booksRecoApi";
import { getFyFromPeriod } from "./purchaseRecoPeriodRange";

type AnnualFile = { name: string; path: string; temporary?: boolean; remoteTemporary?: boolean; error?: string };
type Context = { baseDir: string; gstinFolder: string; fy: string };
const endpoint = "/api/reco/books/8a";

async function cleanup(context: Context, files: AnnualFile[]) {
  const paths = files.filter((file) => file.temporary).map((file) => file.path);
  if (paths.length) await requestJson(`${endpoint}/cleanup`, { method: "POST", body: JSON.stringify({ base_dir: context.baseDir, gstin_folder: context.gstinFolder, paths }) });
  const remote = files.filter((file) => file.remoteTemporary);
  if (remote.length) {
    const clientId = await resolveRemoteCustomer({ gstinFolder: context.gstinFolder });
    for (const file of remote) await requestJson("/api/remote/reco/8a/release", { method: "POST", body: JSON.stringify({ client_id: clientId, input_id: file.path }) });
  }
}

export function useAnnual8aInput(baseDir: string, gstinFolder: string, periods: string[], enabled: boolean) {
  const fy = periods.length ? getFyFromPeriod(periods[0]) : "";
  const remote = isRemoteBrowser();
  const [mode, setMode] = useState<"import" | "existing">("existing");
  const [save, setSave] = useState(true);
  const [files, setFiles] = useState<AnnualFile[]>([]);
  const [existing, setExisting] = useState<AnnualFile[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [lookupError, setLookupError] = useState("");
  const [lookupRevision, setLookupRevision] = useState(0);
  const filesRef = useRef(files);
  const busyRef = useRef(false);
  const hasLoadedExisting = useRef(false);
  const contextKey = `${baseDir}\u0000${gstinFolder}\u0000${fy}`;
  const contextKeyRef = useRef(contextKey);
  contextKeyRef.current = contextKey;
  filesRef.current = files;
  const context = { baseDir, gstinFolder, fy };

  useEffect(() => {
    hasLoadedExisting.current = false;
    setMode("existing");
    setLookupError("");
    setFiles([]); setExisting([]); setConfirmed(false); setLoading(false);
    return () => { if (!busyRef.current) void cleanup(context, filesRef.current).catch(() => undefined); filesRef.current = []; };
  }, [baseDir, gstinFolder, fy]);

  useEffect(() => {
    if (!enabled || mode !== "existing" || !gstinFolder || !fy) return;
    let cancelled = false;
    const isCurrent = () => !cancelled && contextKeyRef.current === contextKey;

    async function loadExisting() {
      setLoading(true);
      setLookupError("");
      try {
        let found: AnnualFile[];
        if (remote) {
          const clientId = await resolveRemoteCustomer({ gstinFolder });
          if (!isCurrent()) return;
          const result = await requestJson<{ files: { name: string; input_id?: string; error?: string }[] }>("/api/remote/reco/8a/list", { method: "POST", body: JSON.stringify({ client_id: clientId, fy }) });
          if (!isCurrent()) return;
          registerProcessingResponse(result, clientId, "gstr8a_vs_2b");
          found = result.files.map((file) => ({ name: file.name, path: file.input_id ?? "", error: file.error }));
        } else {
          const result = await requestJson<{ files: AnnualFile[] }>(`${endpoint}/list`, { method: "POST", body: JSON.stringify({ base_dir: baseDir, gstin_folder: gstinFolder, fy }) });
          found = result.files;
        }
        if (!isCurrent()) return;
        setExisting(found);
        if (!hasLoadedExisting.current && found.length === 1 && found[0].path && !found[0].error) {
          setFiles((current) => current.length ? current : found);
        }
        hasLoadedExisting.current = true;
      } catch (error) {
        if (isCurrent()) setLookupError(error instanceof Error ? error.message : "Could not find existing 8A files.");
      } finally {
        if (isCurrent()) setLoading(false);
      }
    }

    void loadExisting();
    return () => { cancelled = true; };
  }, [enabled, mode, baseDir, gstinFolder, fy, remote, contextKey, lookupRevision]);

  function showExisting() {
    if (mode === "existing") setLookupRevision((current) => current + 1);
    else setMode("existing");
  }

  async function upload(selected: File[]) {
    if (!gstinFolder || !fy) throw new Error("Select a client and financial year first.");
    const added: AnnualFile[] = [];
    try {
      for (const file of selected) {
        if (remote) {
          const result = await uploadBooksRecoInput({ baseDir, gstinFolder, kind: "gstr8a_annual", file });
          if (save) {
            const clientId = await resolveRemoteCustomer({ gstinFolder });
            const stored = await requestJson<{ name: string; input_id: string }>("/api/remote/reco/8a/save", { method: "POST", headers: { "X-Fulminate-Invocation": crypto.randomUUID() }, body: JSON.stringify({ client_id: clientId, fy, input_id: result.storedPath }) });
            registerProcessingResponse(stored, clientId, "gstr8a_vs_2b");
            added.push({ name: stored.name, path: stored.input_id });
            await cleanup(context, [{ name: result.fileName, path: result.storedPath, remoteTemporary: true }]);
          } else added.push({ name: result.fileName, path: result.storedPath, remoteTemporary: true });
          continue;
        }
        const body = new FormData();
        body.append("base_dir", baseDir); body.append("gstin_folder", gstinFolder); body.append("fy", fy);
        body.append("save", String(save)); body.append("file", file);
        const result = await requestFormData<{ stored_path: string; file_name: string }>(`${endpoint}/upload`, body, { method: "POST" });
        added.push({ name: result.file_name, path: result.stored_path, temporary: !save });
      }
    } finally {
      if (contextKeyRef.current === contextKey) {
        setFiles((current) => [...current, ...added]);
        setConfirmed(false);
      } else {
        await cleanup(context, added);
      }
    }
  }

  async function remove(path: string) {
    const removed = files.find((file) => file.path === path);
    if (removed) await cleanup(context, [removed]);
    setFiles((current) => current.filter((file) => file.path !== path));
    setConfirmed(false);
  }

  async function clearTemporary() {
    const temporary = files.filter((file) => file.temporary || file.remoteTemporary);
    await cleanup(context, temporary);
    if (temporary.length) { setFiles((current) => current.filter((file) => !file.temporary && !file.remoteTemporary)); setConfirmed(false); }
  }

  function toggleExisting(file: AnnualFile) {
    setFiles((current) => current.some((item) => item.path === file.path) ? current.filter((item) => item.path !== file.path) : [...current, file]);
    setConfirmed(false);
  }

  return { fy, remote, mode, setMode, showExisting, save, setSave, files, existing, confirmed, setConfirmed, loading, lookupError, upload, remove, clearTemporary, toggleExisting, setRunning: (running: boolean) => { busyRef.current = running; } };
}
