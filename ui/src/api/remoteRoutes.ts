/** Explicit UI adapter paths. Backend and gateway independently admit each route. */
export function remoteRoute(path: string): string {
  const parsed = new URL(path, "https://fulminate.invalid");
  if (/^\/api\/app-auth\/users(?:\/[^/]+(?:\/grants|\/disable)?)?$/.test(parsed.pathname)) return path;
  const routes: Record<string, string> = {
    "/api/app-auth/login": "/api/app-auth/login",
    "/api/app-auth/me": "/api/app-auth/me",
    "/api/app-auth/logout": "/api/app-auth/logout",
    "/api/app-auth/change-initial-password": "/api/app-auth/change-initial-password",
    "/clients": "/api/remote/clients",
    "/segments": "/api/remote/segments",
    "/api/modules": "/api/remote/modules",
    "/api/upcoming": "/api/upcoming",
    "/api/notices/upcoming": "/api/notices/upcoming",
    "/api/notices/upcoming/saved": "/api/notices/upcoming/saved",
    "/api/notices/upcoming/client": "/api/notices/upcoming/client",
    "/settings/global": "/api/remote/settings/global",
    "/browser/mode": "/api/remote/browser/mode",
    "/health": "/api/remote/health",
    "/api/activity": "/api/remote/activity",
    "/api/activity/events": "/api/remote/activity/events",
    "/api/activity/notifications/read": "/api/remote/activity/notifications/read",
  };
  if (parsed.pathname.startsWith("/api/remote/")) return path;
  const mapped = routes[parsed.pathname];
  if (!mapped) throw new Error("This action is not available through remote access yet. Use the desktop app.");
  return mapped + parsed.search;
}
