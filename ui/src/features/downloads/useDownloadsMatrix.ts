import { useEffect, useMemo, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAppStatus } from "../../app/status/AppStatusContext";
import { fetchDownloadsMatrix, triggerDownloadsSync } from "./api";

type UseDownloadsMatrixOptions = { gstin: string; gstinFolder: string; username: string; announceMissingIndex?: boolean };

export function useDownloadsMatrix({ gstin, gstinFolder, username, announceMissingIndex = false }: UseDownloadsMatrixOptions) {
  const queryClient = useQueryClient();
  const { pushNotification } = useAppStatus();
  const announcedIndexNotice = useRef("");
  const observedScan = useRef("");
  const queryKey = useMemo(() => ["downloads", "matrix", username, gstinFolder, gstin] as const, [gstin, gstinFolder, username]);
  const syncMutation = useMutation({
    mutationFn: (rebuildIndex: boolean) => triggerDownloadsSync({ gstinFolder, gstin, rebuildIndex }),
    onMutate: () => { if (announceMissingIndex) observedScan.current = gstinFolder; },
    onError: () => { observedScan.current = ""; },
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey }); },
  });
  const matrixQuery = useQuery({
    queryKey,
    queryFn: () => fetchDownloadsMatrix({ gstinFolder, gstin }),
    enabled: Boolean(gstinFolder || gstin),
    refetchInterval: (query) => query.state.data?.syncInProgress ? 1500 : false,
  });
  useEffect(() => {
    if (!announceMissingIndex || !gstinFolder || !matrixQuery.data) return;
    if (matrixQuery.data.syncInProgress) {
      observedScan.current = gstinFolder;
      return;
    }
    if (syncMutation.isPending || observedScan.current !== gstinFolder) return;
    observedScan.current = "";
    const counts = matrixQuery.data.sysgenPreparation;
    if (matrixQuery.data.scanStatus !== "completed" || !counts || !Object.keys(counts).length) return;
    const failed = (counts.failed ?? 0) + (counts.cache_write_failed ?? 0);
    const partial = counts.partial ?? 0;
    if (failed || partial) {
      const details = [partial ? `${partial} partial` : "", failed ? `${failed} failed` : ""].filter(Boolean).join(" · ");
      pushNotification(`Some SysGen PDFs need attention · ${details}`, { severity: "warning", dismissAfterMs: null });
    } else {
      const details = [counts.prepared ? `${counts.prepared} prepared` : "", counts.reused ? `${counts.reused} reused` : ""].filter(Boolean).join(" · ");
      pushNotification(`SysGen PDFs ready${details ? ` · ${details}` : ""}`, { severity: "success", dismissAfterMs: 5000 });
    }
  }, [announceMissingIndex, gstinFolder, matrixQuery.data, pushNotification, syncMutation.isPending]);
  useEffect(() => {
    const needsRescan = matrixQuery.data?.indexState === "not_built" || matrixQuery.data?.indexState === "partial";
    if (!announceMissingIndex || !gstinFolder) return;
    const noticeKey = `download-index:${gstinFolder}`;
    const rescanning = syncMutation.isPending || Boolean(matrixQuery.data?.syncInProgress);
    if (!needsRescan && announcedIndexNotice.current === `${noticeKey}:running` && !rescanning) {
      announcedIndexNotice.current = `${noticeKey}:completed`;
      pushNotification("Downloads index rebuilt.", {
        severity: "success", showEyebrow: false, dismissAfterMs: 5000, dedupeKey: noticeKey, action: undefined,
      });
      return;
    }
    if (!needsRescan) return;
    const noticeState = `${noticeKey}:${rescanning ? "running" : "ready"}`;
    if (announcedIndexNotice.current === noticeState) return;
    announcedIndexNotice.current = noticeState;
    pushNotification(rescanning ? "Rebuilding index" : "Rebuild downloads index for faster Exports", {
      severity: "warning",
      showEyebrow: false,
      dismissAfterMs: null,
      dedupeKey: noticeKey,
      action: rescanning ? { loading: true } : {
        label: "Rescan",
        onClick: () => {
          void syncMutation.mutateAsync(false).catch((error) => {
            pushNotification(error instanceof Error ? error.message : "Rescan could not be started.", { severity: "error" });
          });
        },
      },
    });
  }, [announceMissingIndex, gstinFolder, matrixQuery.data?.indexState, matrixQuery.data?.syncInProgress, pushNotification, syncMutation]);
  return { ...matrixQuery, syncMutation, invalidate: async () => queryClient.invalidateQueries({ queryKey }) };
}
