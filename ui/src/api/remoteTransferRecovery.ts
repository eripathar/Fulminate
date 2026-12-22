import { ApiError } from "./client";
import { getRemoteUpload, type RemoteUpload } from "./remoteTransfers";

export function ambiguousTransferFailure(cause: unknown): boolean {
  return cause instanceof ApiError ? cause.status === 0 || cause.status >= 500
    : cause instanceof TypeError || cause instanceof SyntaxError;
}

/** Recover only the existing operation; a known rejection cannot revive an older result. */
export async function recoverRemoteCommit(
  uploadId: string, clientId: string | undefined, execute: () => Promise<RemoteUpload>,
): Promise<RemoteUpload> {
  try { return await execute(); }
  catch (cause) {
    if (!ambiguousTransferFailure(cause)) throw cause;
    const status = await getRemoteUpload(uploadId, clientId).catch(() => null);
    if (!status?.result) throw cause;
    return status;
  }
}
