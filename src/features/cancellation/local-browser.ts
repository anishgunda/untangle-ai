import { request } from "@/services/api";
import type { CancellationTask } from "@/types/domain";

export type BrowserOutcome = "immediate" | "scheduled" | "renewal_disabled" | "unverified";
export type BrowserCommand = { id: string; tool: string; element?: string; direction?: "up" | "down" };
export type LiveTask = CancellationTask & {
  providerUrl: string; capability: string; expiresAt: string; command: BrowserCommand | null; outcome: BrowserOutcome | null;
  browserMode?: "extension" | "cloud"; browserReady?: boolean; paired?: boolean; batched?: boolean;
  discovery?: BrowserDiscovery | null;
  phase?: string | null;
  blockedReason?: string | null;
};

export type BrowserDiscovery = {
  provider: string;
  fields: Record<string, {raw: string; display: string; source_observation: string; evidence_status: string}>;
  retention_offers: {raw: string; source_observation: string}[];
};
type BrowserReply<T> = { ok: true; data: T } | { ok: false; error: string };
type Runtime = {
  lastError?: { message?: string };
  sendMessage: <T>(id: string, message: object, callback: (result?: BrowserReply<T>) => void) => void;
};
export type Control = "pause" | "resume" | "take_control" | "ready" | "open_billing" | "approve" | "stop";

export function browserMessage<T>(id: string, message: object): Promise<T> {
  return new Promise((resolve, reject) => {
    const runtime = (window as unknown as { chrome?: { runtime?: Runtime } }).chrome?.runtime;
    if (!runtime || !/^[a-p]{32}$/.test(id)) {
      reject(Error("Connect the Untangle extension in Chrome."));
      return;
    }
    const timer = window.setTimeout(() => reject(Error("The extension did not respond. Reconnect and try again.")), 8000);
    runtime.sendMessage<T>(id, message, result => {
      const runtimeError = runtime.lastError;
      window.clearTimeout(timer);
      if (runtimeError || !result) reject(Error("The Untangle extension is not connected."));
      else if (!result.ok) reject(Error(result.error));
      else resolve(result.data);
    });
  });
}

const path = "/api/v1/live-cancellations";
export type LiveAvailability = { available: boolean; providerUrl?: string | null; message?: string | null; task: LiveTask | null; browserMode?: "extension" | "cloud" };
const taskPath = (task: LiveTask, action: string) => path + "/" + task.id + "/" + action;
export const liveCancellation = {
  current: (subscription: string, signal?: AbortSignal) =>
    request<LiveAvailability>(path + "/subscriptions/" + encodeURIComponent(subscription), "GET", undefined, signal),
  pair: (task: LiveTask) => request<{ticket:string;workspace:string}>(taskPath(task,"pair"),"POST",{capability:task.capability}),
  start: (subscriptionId: string, pairing?: {extension:string;instance:string}) => request<LiveTask>(path, "POST", { subscriptionId, pairing }),
  preview: (task: LiveTask, signal?: AbortSignal) => request<{ url: string }>(taskPath(task, "preview"), "GET", undefined, signal),
  poll: (task: LiveTask, signal?: AbortSignal) => request<LiveTask>(taskPath(task, "poll"), "POST", { capability: task.capability }, signal),
  result: (task: LiveTask, command: BrowserCommand, observation: object, signal?: AbortSignal) =>
    request<LiveTask>(taskPath(task, "result"), "POST", { ...observation, capability: task.capability, callId: command.id }, signal),
  control: (task: LiveTask, action: Control) =>
    request<LiveTask>(taskPath(task, "control"), "POST", { capability: task.capability, action, approvalId: task.approval?.id }),
};

export function taskMessage<T>(id: string, task: LiveTask, type: string, payload?: object) {
  return browserMessage<T>(id, { type, taskId: task.id, capability: task.capability, ...payload });
}

export function openTask(id: string, task: LiveTask, reuseProviderTab: boolean, background = false) {
  return taskMessage<{ split: boolean; connected?:boolean }>(id, task, "start", { url: task.providerUrl, expiresAt: task.expiresAt, reuseProviderTab, background, batch: task.batched });
}
