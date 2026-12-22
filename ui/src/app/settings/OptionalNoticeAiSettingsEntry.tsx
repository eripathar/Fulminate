import { lazy, Suspense } from "react";
import { OptionalModuleBoundary } from "../modules/OptionalModuleBoundary";
import { useModuleRegistry } from "../modules/useModuleRegistry";

const NoticeAiSettingsPanel = lazy(() => import("./NoticesAiSettingsModule"));

export function OptionalNoticeAiSettingsEntry({ active }: { active: boolean }) {
  const { hasModule } = useModuleRegistry();
  if (!active) return null;
  if (!hasModule("notices-ai")) return <div className="unified-settings-page"><header className="unified-settings-page__heading"><h2>Local LLM — Notice AI</h2><p>This optional module is not available in this app run.</p></header></div>;

  return (
    <OptionalModuleBoundary moduleName="Notices AI Settings"><Suspense fallback={<p className="global-settings-modal__message">Loading Local LLM settings...</p>}><NoticeAiSettingsPanel /></Suspense></OptionalModuleBoundary>
  );
}
