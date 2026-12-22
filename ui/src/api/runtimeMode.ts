import { remoteBrowserRuntime, scopedRemoteRuntime } from "virtual:fulminate-dev-runtime";

/** True when the scoped new interface is selected at build time. */
export function isScopedRemote(): boolean {
  return scopedRemoteRuntime;
}

/** The isolated Vite server proxies API traffic on the browser's HTTPS origin. */
export function isFullDevelopmentRemote(): boolean {
  return remoteBrowserRuntime && !scopedRemoteRuntime;
}

/** True when browser transfers replace host file and folder actions. */
export function usesBrowserFileTransfer(): boolean {
  return remoteBrowserRuntime;
}

/** True for either exposed browser profile; retained for remote transport behavior. */
export function isRemoteBrowser(): boolean {
  return remoteBrowserRuntime;
}
