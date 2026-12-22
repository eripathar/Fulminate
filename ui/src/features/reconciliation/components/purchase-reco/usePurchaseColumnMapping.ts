import { useEffect, useRef, useState } from "react";
import { inspectPurchaseColumns, type PurchaseMappingInspection } from "../../purchaseColumnMappingApi";

export function usePurchaseColumnMapping(path: string | undefined, enabled: boolean, inspectColumns = inspectPurchaseColumns) {
  const [inspection, setInspection] = useState<PurchaseMappingInspection | null>(null);
  const [applied, setApplied] = useState<PurchaseMappingInspection | null>(null);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [sheetName, setSheetName] = useState<string | undefined>();
  const inspectionRequestRef = useRef(0);

  async function inspect(headerRow?: number, mapping?: Record<string, number>, nextSheetName?: string) {
    if (!path || !enabled) return null;
    const requestId = inspectionRequestRef.current + 1;
    inspectionRequestRef.current = requestId;
    setLoading(true); setError("");
    try {
      const next = await inspectColumns(path, headerRow, mapping, nextSheetName);
      if (requestId !== inspectionRequestRef.current) return null;
      setInspection(next);
      setSheetName(next.sheet_name || undefined);
      return next;
    } catch (reason) {
      if (requestId !== inspectionRequestRef.current) return null;
      setError(reason instanceof Error ? reason.message : "Could not inspect the purchase workbook.");
      return null;
    } finally {
      if (requestId === inspectionRequestRef.current) setLoading(false);
    }
  }

  useEffect(() => {
    inspectionRequestRef.current += 1;
    setInspection(null); setApplied(null); setOpen(false); setError(""); setSheetName(undefined);
    if (!path || !enabled) return;
    let active = true;
    void inspect(undefined, undefined, undefined).then((next) => {
      if (!active) return;
      if (!next) { setOpen(true); return; }
      const needsConfirmation = next.requires_mapping_review || next.import_mode !== "normal" || next.header_row !== 1
        || Object.values(next.column_mapping).length === 0;
      if (needsConfirmation) setOpen(true); else setApplied(next);
    });
    return () => { active = false; };
  }, [path, enabled, inspectColumns]);

  return {
    inspection, applied, open, loading, error, enabled,
    openModal: () => setOpen(true), closeModal: () => setOpen(false),
    clearError: () => setError(""),
    preview: (headerRow: number, mapping: Record<string, number>) => inspect(headerRow, mapping, sheetName),
    refreshHeaderRow: (headerRow: number) => inspect(headerRow, undefined, sheetName),
    refreshSheet: (nextSheetName: string) => {
      setApplied(null);
      return inspect(undefined, undefined, nextSheetName);
    },
    apply: (next: PurchaseMappingInspection) => { setApplied(next); setInspection(next); setOpen(false); },
    canRun: !enabled || Boolean(applied),
  };
}
