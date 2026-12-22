import "../../styles/downloads-page.css";
import "../../styles/downloads-action-bar.css";
import "../../styles/downloads-responsive.css";
import "../../styles/downloads-matrix.css";
import "../../styles/downloads-matrix-cells.css";
import type { ComponentProps } from "react";

import { DownloadsPage } from "./components/DownloadsPage";
import { MoreDownloadsPage } from "./components/MoreDownloadsPage";

export default function DownloadsModule(props: ComponentProps<typeof DownloadsPage> & { page?: number; noticesAvailable?: boolean }) {
  const { page = 1, noticesAvailable = false, ...pageProps } = props;
  if (page === 2) {
    return noticesAvailable
      ? <MoreDownloadsPage selectedClient={pageProps.selectedClient} ensurePortalReady={pageProps.ensurePortalReady} onStatusEvent={pageProps.onStatusEvent} onNavigatePage={pageProps.onNavigatePage} />
      : <section className="downloads-page"><div className="downloads-matrix-shell"><div className="downloads-loading">More downloads coming soon.</div></div></section>;
  }
  return <DownloadsPage {...pageProps} />;
}
