/** Preserve an invocation across a lost acknowledgement, without storing its inputs. */
export async function withRemoteInvocation<T>(path: string, body: unknown, operation: (headers: HeadersInit) => Promise<T>): Promise<T> {
  if (!/\/(?:run-job|prepare-job)$/.test(path) || typeof sessionStorage === "undefined") return operation({});
  const encoded = new TextEncoder().encode(JSON.stringify([path, body]));
  const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", encoded))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  const storageKey = `fulminate-invocation:${hash}`;
  let id: string;
  try {
    id = sessionStorage.getItem(storageKey) || crypto.randomUUID();
    sessionStorage.setItem(storageKey, id);
  } catch { id = crypto.randomUUID(); }
  try {
    const result = await operation({ "X-Fulminate-Invocation": id });
    try { sessionStorage.removeItem(storageKey); } catch { /* Storage is optional. */ }
    return result;
  } catch (error) {
    const status = typeof error === "object" && error !== null && "status" in error ? Number(error.status) : 0;
    if (status >= 400 && status < 500) {
      try { sessionStorage.removeItem(storageKey); } catch { /* Storage is optional. */ }
    }
    throw error;
  }
}
