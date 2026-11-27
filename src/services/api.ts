import type { ActivityEvent, ActivityType, AgentEvent, CancellationTask, Settings, Subscription, WorkspaceData } from "@/types/domain";
import type { DemoTaskService, SubscriptionService, WorkspaceService } from "./contracts";

export class ApiRequestError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

interface Page<T> { items: T[]; total: number; page: number; limit: number }

export async function request<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method, cache: "no-store", credentials: "same-origin", signal,
    ...(body === undefined ? {} : { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new ApiRequestError(response.status, result?.error?.message ?? "The request could not be completed.");
  if (!result || typeof result !== "object" || !("data" in result)) throw new ApiRequestError(502, "The server returned an unexpected response.");
  return result.data as T;
}

export const workspaceService: WorkspaceService = {
  load(selected, signal) { return request<WorkspaceData>(selected ? `/api/v1/workspace?subscription=${encodeURIComponent(selected)}` : "/api/v1/workspace", "GET", undefined, signal); },
  async updateSettings(settings) { await request<Settings>("/api/v1/settings", "PATCH", settings); },
  async reset() { await request("/api/v1/demo/reset", "POST"); },
};

export const subscriptionService: SubscriptionService = {
  async list() {
    const result: Subscription[] = [];
    for (let page = 1; ; page++) {
      const response = await request<Page<Subscription>>(`/api/v1/subscriptions?limit=100&page=${page}`);
      result.push(...response.items);
      if (result.length >= response.total || response.items.length === 0) return result;
    }
  },
  async getById(id) {
    try { return await request<Subscription>(`/api/v1/subscriptions/${encodeURIComponent(id)}`); }
    catch (error) { if (error instanceof ApiRequestError && error.status === 404) return undefined; throw error; }
  },
  create: value => request<Subscription>("/api/v1/subscriptions", "POST", value),
  update: (id, value) => request<Subscription>(`/api/v1/subscriptions/${encodeURIComponent(id)}`, "PATCH", value),
  async remove(id) { await request(`/api/v1/subscriptions/${encodeURIComponent(id)}`, "DELETE"); },
};

function taskPath(id: string, action = "") { return `/api/v1/tasks/${encodeURIComponent(id)}${action ? "/" + action : ""}`; }
export const taskService: DemoTaskService = {
  startCancellation: (subscriptionId, scenario) => request<CancellationTask>("/api/v1/tasks/cancel", "POST", { subscriptionId, scenario }),
  async getById(id) {
    try { return await request<CancellationTask>(taskPath(id)); }
    catch (error) { if (error instanceof ApiRequestError && error.status === 404) return undefined; throw error; }
  },
  getEvents: id => request<AgentEvent[]>(taskPath(id, "events")),
  pause: id => request<CancellationTask>(taskPath(id, "pause"), "POST"),
  resume: id => request<CancellationTask>(taskPath(id, "resume"), "POST"),
  approve: (id, approvalId) => request<CancellationTask>(taskPath(id, "approve"), "POST", { approvalId }),
  decline: (id, approvalId) => request<CancellationTask>(taskPath(id, "reject"), "POST", { approvalId }),
  simulateLogin: id => request<CancellationTask>(taskPath(id, "login"), "POST"),
  exit: id => request<CancellationTask>(taskPath(id, "exit"), "POST"),
};

export function loadActivity(page: number, type: ActivityType | "", signal?: AbortSignal) {
  return request<Page<ActivityEvent>>(`/api/v1/activity?page=${page}${type ? "&type=" + type : ""}`, "GET", undefined, signal);
}
