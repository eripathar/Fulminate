import { lazy, Suspense } from "react";
import { OptionalModuleBoundary } from "../modules/OptionalModuleBoundary";

const ChatLlmSettingsPanel = lazy(() => import("./ChatLlmSettingsModule"));

export function OptionalChatLlmSettingsEntry() {
  return <OptionalModuleBoundary moduleName="Chat LLM Settings"><Suspense fallback={<p className="global-settings-modal__message">Loading Chat LLM settings...</p>}><ChatLlmSettingsPanel /></Suspense></OptionalModuleBoundary>;
}
