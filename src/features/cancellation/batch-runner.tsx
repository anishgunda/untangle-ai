"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "@/services/api";
import { isTerminal } from "@/lib/task-status";
import { liveCancellation, openTask, taskMessage, type LiveTask } from "./local-browser";

export const batchKey = ["batch-cancellations"];
const batchPath = "/api/v1/budget/cancellations";
export type Pairing = { extension: string; instance: string };
export const batchTasks = {
  list: () => request<LiveTask[]>(batchPath),
  start: (subscriptionIds: string[], pairing: Pairing, requestId: string) =>
    request<LiveTask[]>(batchPath, "POST", { subscriptionIds, pairing, requestId }),
};

export function extensionId() {
  return localStorage.getItem("untangle.extension.id") || process.env.NEXT_PUBLIC_UNTANGLE_EXTENSION_ID || "";
}

export function BatchRunner() {
  const pathname = usePathname();
  const cache = useQueryClient();
  const { data } = useQuery({ queryKey: batchKey, queryFn: batchTasks.list,
    refetchInterval: query => query.state.data?.some(task => !isTerminal(task.status)) ? 5000 : false });
  const latest = useRef(data);
  latest.current = data;

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function tick() {
      const tasks = latest.current ?? [];
      const extension = extensionId();
      const active = tasks.filter(task => !isTerminal(task.status));
      const candidates = active.filter(task => task.status !== "created");
      candidates.push(...active.filter(task => task.status === "created").slice(0, Math.max(0, 3 - candidates.length)));
      try {
        if (!extension) return;
        await Promise.allSettled(candidates.map(async task => {
          if (pathname === "/subscriptions/" + task.subscriptionId) return;
          if (Date.parse(task.expiresAt) <= Date.now()) {
            const next = await liveCancellation.control(task, "stop");
            await taskMessage(extension, task, "close").catch(() => undefined);
            cache.setQueryData<LiveTask[]>(batchKey, previous => previous?.map(entry => entry.id === next.id ? next : entry));
            return;
          }
          if (!["created", "starting", "running", "verifying"].includes(task.status)) return;
          const browser = await openTask(extension, task, false, true);
          if (stopped) return;
          if (!browser.connected) await taskMessage(extension, task, "pair", await liveCancellation.pair(task));
          if (stopped) return;
          const next = await liveCancellation.poll(task);
          if (isTerminal(next.status)) {
            await taskMessage(extension, next, "close").catch(() => undefined);
            void cache.invalidateQueries({ queryKey: ["workspace"] });
          }
          cache.setQueryData<LiveTask[]>(batchKey, previous => previous?.map(entry => entry.id === next.id ? next : entry));
        }));
      } finally {
        if (!stopped) timer = window.setTimeout(() => void tick(), 2400);
      }
    }
    void tick();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [cache, pathname]);

  return null;
}
