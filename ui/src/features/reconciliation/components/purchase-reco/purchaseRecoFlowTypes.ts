import type { UploadedInputFile } from "../../purchaseRecoRecords";

export type TallyState = {
  b2bFile: UploadedInputFile | null;
  b2bSheet: string;
  cdnFile: UploadedInputFile | null;
  cdnSheet: string;
  ignoreReverseCharge: boolean;
  summary: string;
  warning: string;
  rowCount: number;
  importRef: string;
};
