import type { RecoRunRequest } from "./records";

export function buildRecoRunRequestBody(request: RecoRunRequest) {
  return {
    reco_kind: request.recoKind,
    base_dir: request.baseDir,
    gstin_folder: request.gstinFolder,
    fy: request.fy,
    periods: request.periods ?? [],
    purchase_register_xlsx: request.purchaseRegisterPath || null,
    annual_8a_xlsx: request.annual8aPath || null,
    purchase_rows: request.purchaseRows ?? [],
    purchase_import_ref: request.purchaseImportRef ?? null,
    base_source_kind: request.baseSourceKind ?? "gstr1",
    gstr1_paths: request.gstr1Paths ?? [],
    gstr1_pdf_paths: request.gstr1PdfPaths ?? [],
    gstr2b_paths: request.gstr2bPaths ?? [],
    gstr3b_paths: request.gstr3bPaths ?? [],
    ewb_source_kind: request.ewbSourceKind ?? "gst_portal",
    ewb_paths: request.ewbPaths ?? [],
    einv_paths: request.einvPaths ?? [],
    algo_config: request.algoConfig ?? {},
    allow_missing_periods: request.allowMissingPeriods ?? false,
    taxable_tolerance: request.taxableTolerance ?? 1,
    date_tolerance_days: request.dateToleranceDays ?? 0,
    fuzzy_threshold: request.fuzzyThreshold ?? 0.85,
    review_state: request.reviewState ?? {},
  };
}
