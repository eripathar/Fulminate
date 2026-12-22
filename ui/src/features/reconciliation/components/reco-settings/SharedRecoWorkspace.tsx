import type { ReactNode } from "react";
import type { SelectedClient } from "../../../clients/records";
import { useDownloadsMatrix } from "../../../downloads/useDownloadsMatrix";

function DownloadsIndexNotice({ client }: { client: SelectedClient }) {
  useDownloadsMatrix({
    username: client.username,
    gstin: client.gstin,
    gstinFolder: client.gstinFolder ?? "",
    announceMissingIndex: true,
  });
  return null;
}

export function SharedRecoWorkspace({
  banners,
  children,
  footer,
  footerAfterCard,
  ariaLabel = "Reco workspace",
  downloadIndexClient,
}: {
  banners?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  footerAfterCard: number;
  ariaLabel?: string;
  downloadIndexClient?: SelectedClient;
}) {
  return (
    <div className="purchase-page__layout">
      {downloadIndexClient ? <DownloadsIndexNotice client={downloadIndexClient} /> : null}
      {banners}
      <section className="ui-reco-workspace" aria-label={ariaLabel}>
        <div className="preco-basic__layout ui-auto-grid ui-auto-grid--reco-cards ui-four-column-grid ui-reco-workspace__grid">
          {children}
          {footer ? <footer className={`ui-reco-workspace__footer ui-reco-workspace__footer--after-${footerAfterCard}`}>{footer}</footer> : null}
        </div>
      </section>
    </div>
  );
}

export function SharedRecoRunFooter({
  isBusy,
  canRun,
  onRun,
}: {
  isBusy: boolean;
  canRun: boolean;
  onRun: () => void;
}) {
  return (
    <button type="button" className="purchase-button purchase-button--primary" disabled={!canRun || isBusy} onClick={onRun}>
      {isBusy ? "Running..." : "Run Reco"}
    </button>
  );
}
