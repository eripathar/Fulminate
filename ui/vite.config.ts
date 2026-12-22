import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { appendFile, readFileSync } from "node:fs";
import type { IncomingMessage } from "node:http";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { optionalModulesPlugin } from "./build/optional-modules";

const DEVELOPMENT_RUNTIME_MODULE = "virtual:fulminate-dev-runtime";
const RESOLVED_DEVELOPMENT_RUNTIME_MODULE = `\0${DEVELOPMENT_RUNTIME_MODULE}`;
const REMOTE_AUTHORIZATION_TIMEOUT_MS = 5000;
const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const VITE_DEVELOPMENT_PATH_PREFIXES = ["/@", "/src/", "/node_modules/", "/assets/"];
type RemoteAuthorization = 200 | 403 | 503 | 504;

function authorizationStatusText(status: 403 | 503 | 504): string {
  return status === 403 ? "Forbidden" : status === 504 ? "Gateway Timeout" : "Service Unavailable";
}

function isAuthorizationTimeout(error: unknown): boolean {
  return error instanceof Error && ["AbortError", "TimeoutError"].includes(error.name);
}

function isViteDevelopmentRequest(url: string, method: string | undefined, accept: string | undefined): boolean {
  const pathname = url.split("?", 1)[0] || "/";
  if (pathname === "/" || pathname === "/index.html" || pathname === "/theme-bootstrap.js" || pathname === "/favicon.ico" || pathname === "/manifest.webmanifest") return true;
  if (VITE_DEVELOPMENT_PATH_PREFIXES.some((prefix) => pathname.startsWith(prefix))) return true;
  return (method === "GET" || method === "HEAD")
    && Boolean(accept?.includes("text/html"))
    && !["/docs", "/redoc", "/openapi.json"].includes(pathname);
}

function readDevelopmentSidecarToken(): string {
  const configured = process.env.VITE_SIDECAR_TOKEN?.trim();
  if (configured) return configured;

  const localAppData = process.env.LOCALAPPDATA?.trim()
    || join(homedir(), ".local", "share");
  const locatorPath = join(localAppData, "Fulminate", "sidecar-runtime-browser-dev.json");
  try {
    const payload = JSON.parse(readFileSync(locatorPath, "utf8")) as { bearer_token?: unknown };
    const token = typeof payload.bearer_token === "string" ? payload.bearer_token.trim() : "";
    return /^[a-f0-9]{64}$/i.test(token) ? token : "";
  } catch {
    return "";
  }
}

function readDevelopmentRuntime(): { baseUrl: string; token: string } {
  const localAppData = process.env.LOCALAPPDATA?.trim()
    || join(homedir(), ".local", "share");
  const locatorPath = join(localAppData, "Fulminate", "sidecar-runtime-browser-dev.json");
  try {
    const payload = JSON.parse(readFileSync(locatorPath, "utf8")) as {
      base_url?: unknown;
      bearer_token?: unknown;
    };
    const baseUrl = typeof payload.base_url === "string" ? payload.base_url.trim() : "";
    const token = typeof payload.bearer_token === "string" ? payload.bearer_token.trim() : "";
    if (!/^http:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(baseUrl)) {
      return { baseUrl: "", token: "" };
    }
    return {
      baseUrl: baseUrl.replace(/\/+$/, ""),
      token: /^[a-f0-9]{64}$/i.test(token) ? token : "",
    };
  } catch {
    return { baseUrl: "", token: "" };
  }
}

function remoteRequesterIdentity(request: { headers: Record<string, string | string[] | undefined> }): string {
  const value = request.headers["tailscale-user-login"];
  if (Array.isArray(value)) return "";
  const identity = String(value || "").trim().toLowerCase();
  return identity && !/[\x00-\x20]/.test(identity) ? identity : "";
}

export default defineConfig(({ command, mode }) => {
 const remote = mode === "remote";
 const local = mode === "local-browser";
 const remoteRuntime = remote || process.env.FULMINATE_REMOTE_BROWSER_DEV === "1";
 const fullDevelopment = command === "serve" && process.env.FULMINATE_REMOTE_BROWSER_DEV === "1";
 const remoteHost = process.env.FULMINATE_REMOTE_BROWSER_HOST?.trim().toLowerCase() || "";
 const remoteOrigin = `https://${remoteHost}`;
 const upstream = process.env.FULMINATE_REMOTE_UPSTREAM || "";
 const remoteToken = process.env.FULMINATE_REMOTE_BROWSER_TOKEN || "";
 const policyToken = process.env.FULMINATE_REMOTE_POLICY_TOKEN || "";
 if (fullDevelopment && (!remoteHost || !/^http:\/\/127\.0\.0\.1:\d+$/.test(upstream)
     || !remoteToken || !policyToken)) {
   throw new Error("Start Development Remote from Fulminate Remote Access settings.");
 }
 return ({
  ...(fullDevelopment ? { envPrefix: [], envDir: false as const, cacheDir: "node_modules/.vite-remote" } : {}),
  define: { "import.meta.env.VITE_APP_VERSION": JSON.stringify(JSON.parse(readFileSync(resolve("package.json"), "utf8")).version.replace(/-alpha\.(\d+)$/, "a$1")), ...(command === "build" ? { "import.meta.env.VITE_SIDECAR_TOKEN": JSON.stringify("") } : {}), ...(local ? { "import.meta.env.VITE_SIDECAR_URL": JSON.stringify("") } : {}) },
  publicDir: remote ? false : "public",
  plugins: [
    optionalModulesPlugin(),
    {
      name: "fulminate-remote-client",
      enforce: "pre",
      resolveId(source, importer) {
        if (remoteRuntime && importer && source.indexOf(".") === 0) {
          const requested = resolve(importer.replace(/[/\\][^/\\]+$/, ""), source);
          const importerPath = resolve(importer);
          const browserWorkflowClients = new Set([
            resolve("src/features/overview/consoApi"),
            resolve("src/features/downloads/api"),
            resolve("src/features/reconciliation/api"),
            resolve("src/features/reconciliation/booksRecoApi"),
            resolve("src/features/reconciliation/purchaseRecoApi"),
            resolve("src/features/reconciliation/randomRecoApi"),
            resolve("src/features/reconciliation/outwardRecoApi"),
            resolve("src/features/reconciliation/recoInputApi"),
            resolve("src/features/reconciliation/recoSettingsApi"),
            resolve("src/features/reconciliation/purchaseColumnMappingApi"),
            resolve("src/features/reconciliation/reviewApi"),
          ]);
          const adapters: Record<string, string> = {
            [resolve("src/features/downloads/fileOperations")]: "src/api/remoteDownloadFileOperations.ts",
            [resolve("src/features/returnImport/api")]: "src/api/remoteReturnImportApi.ts",
            [resolve("src/shared/openOutputPath")]: "src/api/remoteOutputPaths.ts",
            [resolve("src/features/clients/portalApi")]: "src/api/remotePortalApi.ts",
          };
          if (remote) {
            adapters[resolve("src/api/client")] = "src/api/remoteClient.ts";
            adapters[resolve("src/app/settings/GlobalSettingsModal")] = "src/api/RemoteGlobalSettingsModal.tsx";
          } else if (requested === resolve("src/api/client") && browserWorkflowClients.has(importerPath.replace(/\.(tsx?|jsx?)$/, ""))) {
            return this.resolve(resolve("src/api/remoteClient.ts"), importer, { skipSelf: true });
          }
          if (adapters[requested]) return this.resolve(resolve(adapters[requested]), importer, { skipSelf: true });
        }
        return null;
      },
      generateBundle() {
        if (remote) {
          const outputModules = [...this.getModuleIds()].filter((id) => id.replace(/\\/g, "/").endsWith("/src/api/remoteOutputPaths.ts"));
          if (outputModules.length !== 1) this.error("Remote downloads must use one shared output registry.");
        }
        if (remote) this.emitFile({ type: "asset", fileName: "theme-bootstrap.js", source: readFileSync(resolve("public/theme-bootstrap.js"), "utf8") });
      },
    },
    react(),
    {
      name: "fulminate-dev-runtime",
      transformIndexHtml() {
        if (!fullDevelopment) return;
        return [
          { tag: "p", attrs: { id: "fulminate-hmr-status", role: "status", hidden: true },
            children: "Live updates could not connect. Check Tailscale and reload this page.", injectTo: "body" },
          { tag: "script", attrs: { type: "module" }, injectTo: "body", children: `
            import { createHotContext } from "/@vite/client";
            const hot = createHotContext("/_fulminate/hmr-status");
            const notice = document.getElementById("fulminate-hmr-status");
            const show = () => { notice.hidden = false; };
            const deadline = setTimeout(show, 10000);
            hot.on("fulminate:hmr-ready", () => { clearTimeout(deadline); notice.hidden = true; });
            hot.on("vite:ws:disconnect", show);
            hot.send("fulminate:hmr-check");
          ` },
        ];
      },
      resolveId(id) {
        return id === DEVELOPMENT_RUNTIME_MODULE
          ? RESOLVED_DEVELOPMENT_RUNTIME_MODULE
          : null;
      },
      load(id) {
        if (id !== RESOLVED_DEVELOPMENT_RUNTIME_MODULE) {
          return null;
        }
        const remoteBrowserDev = remoteRuntime;
        const scoped = remote;
        const token = command === "serve" && !remoteBrowserDev ? readDevelopmentSidecarToken() : "";
        return [
          `export const developmentSidecarToken = ${JSON.stringify(token)};`,
          `export const remoteBrowserRuntime = ${JSON.stringify(remoteBrowserDev)};`,
          `export const scopedRemoteRuntime = ${JSON.stringify(scoped)};`,
        ].join("\n");
      },
      configureServer(server) {
        if (fullDevelopment) {
          server.ws.on("fulminate:hmr-check", (_data, client) => client.send("fulminate:hmr-ready", {}));
          server.middlewares.use("/__open-in-editor", (_request, response) => {
            response.writeHead(403, { "Cache-Control": "no-store" }).end("This operation is available only on the host PC.");
          });
        }
        const authorize = async (request: IncomingMessage, proof = ""): Promise<RemoteAuthorization> => {
          const start = performance.now();
          const observed = (outcome: string) => {
            const pathname = (request.url || "").split("?")[0];
            const job = pathname.match(/\/conso\/job\/([a-f0-9-]{36})(?:\/|$)/);
            const kind = proof ? "probe" : job ? "job-status" : pathname.endsWith("/conso/run-job") ? "job-start" : "other";
            appendFile(join(tmpdir(), "fulminate-live-auth-measurement.ndjson"),
              JSON.stringify({ at: Date.now(), ms: performance.now() - start, outcome, kind, job: job?.[1], pid: process.pid }) + "\n", () => {});
          };
          const identity = remoteRequesterIdentity(request);
          const { remoteAddress, remotePort, localAddress, localPort } = request.socket;
          if ((!identity && !proof) || remoteAddress !== "127.0.0.1" || localAddress !== "127.0.0.1"
              || localPort !== 5174 || !remotePort) return 403;
          try {
            const response = await fetch(`${upstream}/internal/remote-access/authorize`, {
              method: "POST",
              headers: { Authorization: `Bearer ${policyToken}`, "Content-Type": "application/json" },
              body: JSON.stringify({ provider: "tailscale", identity, mode: "full-development", peer_port: remotePort,
                probe: Boolean(proof), proof }),
              signal: AbortSignal.timeout(REMOTE_AUTHORIZATION_TIMEOUT_MS),
            });
            if (response.status === 403) {
              observed("denied-upstream-403");
              return 403;
            }
            if (response.status === 504) {
              observed("timeout-upstream-504");
              return 504;
            }
            if (response.status !== 200) {
              observed(`unavailable-upstream-${response.status}`);
              return 503;
            }
            let payload: { allowed?: unknown };
            try {
              payload = await response.json() as { allowed?: unknown };
            } catch (error) {
              if (isAuthorizationTimeout(error)) {
                observed("timeout");
                return 504;
              }
              observed("invalid-response");
              return 503;
            }
            if (typeof payload?.allowed !== "boolean") {
              observed("invalid-response");
              return 503;
            }
            observed(payload.allowed ? "allowed" : "denied");
            return payload.allowed ? 200 : 403;
          } catch (error) {
            const timedOut = isAuthorizationTimeout(error);
            observed(timedOut ? "timeout" : error instanceof Error ? error.name : "error");
            return timedOut ? 504 : 503;
          }
        };
        const expectedHost = (request: IncomingMessage) => {
          const hosts = request.headersDistinct.host;
          return hosts?.length === 1 && (hosts[0] === remoteHost || hosts[0] === `${remoteHost}:443`);
        };
        server.middlewares.use((request, response, next) => {
          if (!fullDevelopment) return next();
          const origin = request.headers.origin;
          if (!expectedHost(request) || ((origin !== undefined || MUTATING_METHODS.has(request.method || "")) && origin !== remoteOrigin)) {
            response.writeHead(403, { "Cache-Control": "no-store" }).end("Remote origin is not permitted.");
            return;
          }
          const probe = request.url === "/_fulminate/connection-check";
          const proof = probe ? request.headers["x-fulminate-connection-check"] : "";
          if (typeof proof !== "string" || (probe && (request.method !== "GET" || !/^[A-Za-z0-9_-]{43}$/.test(proof)))) {
            response.writeHead(403, { "Cache-Control": "no-store" }).end("Remote access is not permitted.");
            return;
          }
          void authorize(request, proof).then((authorization) => {
            if (authorization === 200) {
              if (!probe) return next();
              response.writeHead(200, { "Cache-Control": "no-store", "Content-Type": "application/json" })
                .end(JSON.stringify({ connection_check: proof }));
              return;
            }
            response.statusCode = authorization;
            response.setHeader("Cache-Control", "no-store");
            response.end(authorization === 403
              ? "Remote access denied. Ask the host to check your Tailscale login and Development Remote grant."
              : authorization === 504
                ? "Remote authorization timed out. Try again."
                : "Remote authorization is temporarily unavailable. Try again.");
          });
        });
        server.middlewares.use("/__fulminate/dev-runtime", (_request, response) => {
          const remoteBrowserDev = process.env.FULMINATE_REMOTE_BROWSER_DEV === "1" || process.env.FULMINATE_REMOTE_PROFILE === "scoped";
          response.statusCode = 200;
          response.setHeader("Cache-Control", "no-store");
          response.setHeader("Content-Type", "application/json");
          response.end(JSON.stringify(remoteBrowserDev ? { baseUrl: "", token: "" } : readDevelopmentRuntime()));
        });
        if (fullDevelopment) return () => {
          const httpServer = server.httpServer;
          if (!httpServer) throw new Error("Remote development requires its own HTTP server.");
          // Vite registers HMR before configureServer and proxy upgrades afterwards.
          // Gate both in the post-hook; parallel upgrade listeners cannot await authorization.
          const upgradeListeners = httpServer.rawListeners("upgrade");
          httpServer.removeAllListeners("upgrade");
          httpServer.on("upgrade", (request, socket, head) => {
            const dispatch = () => {
              if (!socket.destroyed) for (const listener of upgradeListeners) listener.call(httpServer, request, socket, head);
            };
            const reject = (status: 403 | 503 | 504) => {
              if (!socket.destroyed) socket.end(
                `HTTP/1.1 ${status} ${authorizationStatusText(status)}\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`,
              );
            };
            if (!expectedHost(request) || request.headers.origin !== remoteOrigin) return reject(403);
            void authorize(request).then((authorization) => {
              if (authorization === 200) dispatch();
              else reject(authorization);
            });
          });
        };
      },
    },
  ],
  server: {
    host: "127.0.0.1",
    port: fullDevelopment ? 5174 : 5173,
    strictPort: true,
    allowedHosts: fullDevelopment ? [remoteHost] : [],
    ...(fullDevelopment ? {
      hmr: { protocol: "wss", host: remoteHost, clientPort: 443, path: "/_fulminate/hmr" },
      cors: false,
      fs: { allow: [resolve(".")] },
    } : {}),
    proxy: {
      "^/": {
        target: fullDevelopment ? upstream : "http://127.0.0.1:8765",
        changeOrigin: true,
        bypass(request) {
          return isViteDevelopmentRequest(request.url || "/", request.method, request.headers.accept) ? request.url : undefined;
        },
        configure(proxy) {
          proxy.on("proxyReq", (proxyRequest) => {
            const token = fullDevelopment ? remoteToken : readDevelopmentSidecarToken();
            if (token) proxyRequest.setHeader("Authorization", `Bearer ${token}`);
            if (fullDevelopment) proxyRequest.setHeader("X-Fulminate-Vite-Profile", "full-development");
          });
        },
          },
      },
    },
  build: {
    outDir: remote ? "dist-remote" : local ? "dist-local" : "dist",
    manifest: true,
    rollupOptions: {
      input: remote ? { main: "index.html" } : {
        main: "index.html",
        mcpApproval: "mcp-approval.html",
        splashscreen: "splashscreen.html",
      },
    },
  },
 });
});
