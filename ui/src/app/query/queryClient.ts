import { QueryClient } from "@tanstack/react-query";

export const appQueryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 2000,
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => (error as Error & { detail?: { code?: unknown } }).detail?.code !== "APP_SESSION_REQUIRED" && error.name !== "AbortError" && failureCount < 1,
    },
  },
});
