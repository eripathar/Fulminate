import type { ComponentProps } from "react";
import { isScopedRemote } from "../../api/runtimeMode";
import type { SavedUpcomingNotice, UpcomingNoticeTarget } from "../clients/upcomingApi";
import "../../styles/portal-cases.css";
import "../../styles/notices.css";
import { NoticesPage } from "./components/NoticesPage";
import { UpcomingClientNotices, UpcomingHostNotice } from "./components/UpcomingSavedNotices";

type NoticesModuleProps = Omit<ComponentProps<typeof NoticesPage>, "highlightedNotice"> & {
  target: UpcomingNoticeTarget | null;
  onBack: () => void;
};

export default function NoticesModule({ target, onBack, ...pageProps }: NoticesModuleProps) {
  if (isScopedRemote()) {
    const client = pageProps.selectedClient;
    return <UpcomingClientNotices
      key={client.clientId}
      clientId={client.clientId}
      clientName={client.displayName}
      noticeKey={target?.notice_key}
      onBack={onBack}
    />;
  }

  const renderPage = (highlightedNotice?: SavedUpcomingNotice) => (
    <NoticesPage {...pageProps} highlightedNotice={highlightedNotice} />
  );
  return target ? <UpcomingHostNotice target={target} onBack={onBack} renderPage={renderPage} /> : renderPage();
}
