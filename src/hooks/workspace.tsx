"use client";

import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { ApiRequestError, workspaceService } from "@/services";
import { workspaceSignInPath } from "@/lib/auth-config";
import { canAdvance } from "@/lib/task-status";
import type { WorkspaceData } from "@/types/domain";

interface Workspace {
  data: WorkspaceData | null;
  error: string | null;
  refresh: () => Promise<void>;
  run: <T>(operation: () => Promise<T>, success?: string) => Promise<boolean>;
}

const WorkspaceContext = createContext<Workspace | null>(null);

function redirectExpired(error: unknown) {
  if (error instanceof ApiRequestError && error.status === 401) {
    window.location.assign(workspaceSignInPath(window.location.pathname + window.location.search));
  }
}

function WorkspaceState({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const selected = /^\/subscriptions\/([a-f0-9-]{36})$/i.exec(pathname)?.[1];
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["workspace", selected ?? ""],
    queryFn: ({ signal }) => workspaceService.load(selected, signal),
    refetchInterval: current => current.state.data?.tasks.some(task => canAdvance(task.status)) ? 700 : false,
  });
  const data = query.data ?? null;
  const refresh = useCallback(async () => { await client.invalidateQueries({ queryKey: ["workspace"] }); }, [client]);
  useEffect(() => { if (query.error) redirectExpired(query.error); }, [query.error]);

  const appearance = data?.settings.appearance;
  useEffect(() => {
    if (!appearance) return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => document.documentElement.classList.toggle("dark", appearance === "dark" || (appearance === "system" && media.matches));
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [appearance]);

  const run = useCallback(async <T,>(operation: () => Promise<T>, success?: string) => {
    try {
      await operation();
      await Promise.all([refresh(), client.invalidateQueries({ queryKey: ["activity"] })]);
      if (success) toast.success(success);
      return true;
    } catch (cause) {
      redirectExpired(cause);
      toast.error(cause instanceof Error ? cause.message : "Something went wrong. Try again.");
      return false;
    }
  }, [client, refresh]);
  const error = query.error?.message ?? null;
  const value = useMemo(() => ({ data, error, refresh, run }), [data, error, refresh, run]);
  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: { queries: {
      staleTime: 0, retry: (attempt, error) => !(error instanceof ApiRequestError && error.status < 500) && attempt < 1,
    } },
  }));
  return <QueryClientProvider client={client}><WorkspaceState>{children}</WorkspaceState></QueryClientProvider>;
}

export function useWorkspace() {
  const context = useContext(WorkspaceContext);
  if (!context) throw new Error("WorkspaceProvider is required.");
  return context;
}
