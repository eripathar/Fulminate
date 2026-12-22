import type { RecoKind } from "./records";

export type BooksRecoKind = Extract<RecoKind, "purchase_vs_2b" | "sales_vs_gstr1" | "random_reco" | "gstr8a_vs_2b">;

export type BooksRecoUiConfig = {
  recoKind: BooksRecoKind;
  pageTitle: string;
  setupErrorText: string;
  runErrorText: string;
  readyNote: string;
  workbookLabel: string;
  workbookExtensions: readonly string[];
  workbookSectionTitle: string;
  workbookPickerTitle: string;
  workbookUploadErrorText: string;
  workbookSelectErrorText: string;
  workbookTemplateErrorText: string;
  workbookTemplateStatusText: string;
  workbookTemplateStoredMessage: string;
  inputStatusPlaceholder: string;
  partyNameLabel: string;
  partySourceBooksLabel: string;
  partySourcePortalLabel: string;
  partySourceKeepBothLabel: string;
  portalNameLabel: string;
  tallyEnabled: boolean;
  templateEnabled: boolean;
  tallyButtonLabel: string;
  tallyImportErrorText: string;
  tallyOpenLabel: string;
  missingDownloadTitle: string;
  missingDownloadProgressText: string;
  missingDownloadSuccessText: string;
  missingDownloadReturnType: "GSTR2B" | "GSTR1";
  successTitle: string;
  successOpenNote: string;
  booksOnlySummaryLabel: string;
  portalOnlySummaryLabel: string;
  noteSignPhase: {
    title: string;
    subtitle: string;
    applyLabel: string;
    completedLabel: string;
    action: string;
  };
};

export const BOOKS_RECO_UI_CONFIG: Record<BooksRecoKind, BooksRecoUiConfig> = {
  purchase_vs_2b: {
    recoKind: "purchase_vs_2b",
    pageTitle: "Purchase vs 2B",
    setupErrorText: "Failed to load purchase reconciliation setup.",
    runErrorText: "Purchase reconciliation failed.",
    readyNote: "Reco workbook created and folder opened.",
    workbookLabel: "Purchase workbook",
    workbookExtensions: [".xlsx", ".xls", ".csv"],
    workbookSectionTitle: "Import Purchase Register",
    workbookPickerTitle: "Select purchase register file",
    workbookUploadErrorText: "Failed to upload purchase workbook.",
    workbookSelectErrorText: "Failed to select pasted purchase workbook.",
    workbookTemplateErrorText: "Failed to create purchase template.",
    workbookTemplateStatusText: "Close template before reco",
    workbookTemplateStoredMessage: "Purchase Register Import template stored at {path}. Close the workbook before running reco.",
    inputStatusPlaceholder: "Awaiting input...",
    partyNameLabel: "Party Name on export:",
    partySourceBooksLabel: "Books, if not 2B",
    partySourcePortalLabel: "2B, if not books",
    partySourceKeepBothLabel: "Keep both",
    portalNameLabel: "2B",
    tallyEnabled: true,
    templateEnabled: true,
    tallyButtonLabel: "Import from Tally",
    tallyImportErrorText: "Tally import failed.",
    tallyOpenLabel: "Import from Tally",
    missingDownloadTitle: "Downloading missing 2B",
    missingDownloadProgressText: "Downloading GSTR2B JSON...",
    missingDownloadSuccessText: "Missing 2B download complete. Refreshing month visibility.",
    missingDownloadReturnType: "GSTR2B",
    successTitle: "Purchase reconciled",
    successOpenNote: "Reco workbook created and folder opened.",
    booksOnlySummaryLabel: "In books, not in 2B",
    portalOnlySummaryLabel: "In 2B, not in books",
    noteSignPhase: {
      title: "Debit notes found in Purchase Books.",
      subtitle: "Treat them as credit notes to reconcile with GSTR 2B?",
      applyLabel: "Yes — treat selected as credit notes",
      completedLabel: "rows treated as credit notes",
      action: "normalize_document_sign",
    },
  },
  sales_vs_gstr1: {
    recoKind: "sales_vs_gstr1",
    pageTitle: "Sales vs GSTR 1",
    setupErrorText: "Failed to load sales reconciliation setup.",
    runErrorText: "Sales reconciliation failed.",
    readyNote: "Reco workbook created and folder opened.",
    workbookLabel: "Sales workbook",
    workbookExtensions: [".xlsx", ".xls", ".csv"],
    workbookSectionTitle: "Import Sales Register",
    workbookPickerTitle: "Select sales register file",
    workbookUploadErrorText: "Failed to upload sales workbook.",
    workbookSelectErrorText: "Failed to select pasted sales workbook.",
    workbookTemplateErrorText: "Failed to create sales template.",
    workbookTemplateStatusText: "Close template before reco",
    workbookTemplateStoredMessage: "Sales Register template stored at {path}. Close the workbook before running reco.",
    inputStatusPlaceholder: "Awaiting input...",
    partyNameLabel: "Party Name on export:",
    partySourceBooksLabel: "Books, if not GSTR 1",
    partySourcePortalLabel: "GSTR 1, if not books",
    partySourceKeepBothLabel: "Keep both",
    portalNameLabel: "GSTR 1",
    tallyEnabled: true,
    templateEnabled: true,
    tallyButtonLabel: "From Tally",
    tallyImportErrorText: "Tally import failed.",
    tallyOpenLabel: "Import from Tally",
    missingDownloadTitle: "Downloading missing GSTR 1",
    missingDownloadProgressText: "Downloading GSTR1 ZIP...",
    missingDownloadSuccessText: "Missing GSTR 1 download complete. Refreshing month visibility.",
    missingDownloadReturnType: "GSTR1",
    successTitle: "Sales reconciled",
    successOpenNote: "Reco workbook created and folder opened.",
    booksOnlySummaryLabel: "In books, not in GSTR 1",
    portalOnlySummaryLabel: "In GSTR 1, not in books",
    noteSignPhase: {
      title: "Negative Rows - Credit Notes??",
      subtitle: "Confirm the selected rows before reconciliation.",
      applyLabel: "Mark selected as CDN",
      completedLabel: "rows marked as CDN",
      action: "mark_credit_notes",
    },
  },
  random_reco: {
    recoKind: "random_reco",
    pageTitle: "Random Reco",
    setupErrorText: "Failed to load random reconciliation setup.",
    runErrorText: "Random reconciliation failed.",
    readyNote: "Reco workbook created and folder opened.",
    workbookLabel: "Anchor",
    workbookExtensions: [".xlsx", ".xls", ".csv"],
    workbookSectionTitle: "Manual Inputs",
    workbookPickerTitle: "Select manual input file",
    workbookUploadErrorText: "Failed to upload random reco workbook.",
    workbookSelectErrorText: "Failed to select pasted random reco workbook.",
    workbookTemplateErrorText: "Failed to create random reco template.",
    workbookTemplateStatusText: "Close template before reco",
    workbookTemplateStoredMessage: "Random Reco template stored at {path}. Close the workbook before running reco.",
    inputStatusPlaceholder: "Awaiting input...",
    partyNameLabel: "Party Name on export:",
    partySourceBooksLabel: "Anchor, if not Satellite 1",
    partySourcePortalLabel: "Satellite 1, if not Anchor",
    partySourceKeepBothLabel: "Keep both",
    portalNameLabel: "Satellite 1",
    tallyEnabled: false,
    templateEnabled: true,
    tallyButtonLabel: "Import from Tally",
    tallyImportErrorText: "Tally import failed.",
    tallyOpenLabel: "Import from Tally",
    missingDownloadTitle: "Downloading missing source",
    missingDownloadProgressText: "Downloading source...",
    missingDownloadSuccessText: "Missing download complete.",
    missingDownloadReturnType: "GSTR2B",
    successTitle: "Random reco completed",
    successOpenNote: "Reco workbook created and folder opened.",
    booksOnlySummaryLabel: "Anchor only",
    portalOnlySummaryLabel: "Satellite 1 only",
    noteSignPhase: {
      title: "Negative Rows - Credit Notes??",
      subtitle: "Confirm the selected rows before reconciliation.",
      applyLabel: "Mark selected as CDN",
      completedLabel: "rows marked as CDN",
      action: "mark_credit_notes",
    },
  },
  gstr8a_vs_2b: {
    recoKind: "gstr8a_vs_2b", pageTitle: "GSTR 8A vs 2B", setupErrorText: "Failed to load GSTR 8A vs 2B setup.", runErrorText: "GSTR 8A vs 2B reconciliation failed.", readyNote: "Reco workbook created and folder opened.", workbookLabel: "Annual GSTR 8A Excel or ZIP", workbookExtensions: [".xlsx", ".zip"], workbookSectionTitle: "Import Annual GSTR 8A", workbookPickerTitle: "Select GST portal GSTR 8A Excel or ZIP", workbookUploadErrorText: "Failed to upload GSTR 8A workbook.", workbookSelectErrorText: "Failed to select GSTR 8A workbook.", workbookTemplateErrorText: "GSTR 8A is downloaded from the GST portal.", workbookTemplateStatusText: "Ready", workbookTemplateStoredMessage: "", inputStatusPlaceholder: "Awaiting input...", partyNameLabel: "Party name on export:", partySourceBooksLabel: "8A, if not 2B", partySourcePortalLabel: "2B, if not 8A", partySourceKeepBothLabel: "Keep both", portalNameLabel: "2B", tallyEnabled: false, templateEnabled: false, tallyButtonLabel: "", tallyImportErrorText: "", tallyOpenLabel: "", missingDownloadTitle: "Downloading missing 2B", missingDownloadProgressText: "Downloading GSTR2B JSON...", missingDownloadSuccessText: "Missing 2B download complete. Refreshing coverage.", missingDownloadReturnType: "GSTR2B", successTitle: "GSTR 8A reconciled", successOpenNote: "Reco workbook created and folder opened.", booksOnlySummaryLabel: "In 8A, not in 2B", portalOnlySummaryLabel: "In 2B, not in 8A", noteSignPhase: { title: "", subtitle: "", applyLabel: "", completedLabel: "", action: "normalize_document_sign" },
  },
};
