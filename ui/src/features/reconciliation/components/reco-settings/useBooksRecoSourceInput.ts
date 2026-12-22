import { useCallback, useMemo, useState } from "react";
import type { SelectedClient } from "../../../clients/records";
import type { BooksRecoUiConfig } from "../../booksRecoConfig";
import type { UploadedInputFile } from "../../purchaseRecoRecords";
import type { TallyState } from "../purchase-reco/purchaseRecoFlowTypes";
import { useBooksRecoInputActions } from "../purchase-reco/useBooksRecoInputActions";

type Args = {
  config: BooksRecoUiConfig;
  defaultDownloadDir: string;
  selectedClient: SelectedClient;
  selectedPeriodList: string[];
  onPeriodRangeChange: (fromMonth: string, toMonth: string) => void;
  pushStatus: (
    category: "LOGIN_STATUS" | "CONSO_PROGRESS" | "DOWNLOAD_PROGRESS" | "FOLDER_OPEN" | "GENERAL_ERROR",
    message: string,
  ) => void;
  setPageNote: (message: string) => void;
};

function normalizedMonthFromCompact(period: string): string {
  return `${period.slice(2, 6)}-${period.slice(0, 2)}`;
}

export function useBooksRecoSourceInput({
  config,
  defaultDownloadDir,
  selectedClient,
  selectedPeriodList,
  onPeriodRangeChange,
  pushStatus,
  setPageNote,
}: Args) {
  // TODO(source-data): add the deferred “use previous register import?” prompt when register history is introduced.
  const [purchaseFile, setPurchaseFile] = useState<UploadedInputFile | null>(null);
  const [purchaseStatusText, setPurchaseStatusText] = useState(config.inputStatusPlaceholder);
  const [activeInputMode, setActiveInputMode] = useState<"purchase_file" | "tally" | null>(null);
  const [tallyState, setTallyState] = useState<TallyState>({
    b2bFile: null,
    b2bSheet: "",
    cdnFile: null,
    cdnSheet: "",
    ignoreReverseCharge: true,
    summary: "",
    warning: "",
    rowCount: 0,
    importRef: "",
  });
  const selectedPeriodMap = useMemo(
    () => Object.fromEntries(selectedPeriodList.map((period) => [period, true])),
    [selectedPeriodList],
  );
  const updateSelectedPeriods = useCallback((updater: (current: Record<string, boolean>) => Record<string, boolean>) => {
    const periods = Object.entries(updater(selectedPeriodMap))
      .filter(([, selected]) => selected)
      .map(([period]) => period)
      .sort((left, right) => normalizedMonthFromCompact(left).localeCompare(normalizedMonthFromCompact(right)));
    if (periods.length) {
      onPeriodRangeChange(normalizedMonthFromCompact(periods[0]), normalizedMonthFromCompact(periods[periods.length - 1]));
    }
  }, [onPeriodRangeChange, selectedPeriodMap]);

  const inputActions = useBooksRecoInputActions({
    config,
    defaultDownloadDir,
    gstinFolder: selectedClient.gstinFolder,
    activeInputMode,
    setActiveInputMode,
    setPageNote,
    pushStatus,
    setPurchaseFile,
    setPurchaseStatusText,
    setSelectedPeriods: updateSelectedPeriods,
    setTallyState,
    tallyState,
  });

  return {
    ...inputActions,
    activeInputMode,
    purchaseFile,
    purchaseStatusText,
    sourceSummary: activeInputMode === "tally" ? tallyState.summary || `${config.tallyButtonLabel} ready` : purchaseStatusText,
    tallyState,
  };
}
