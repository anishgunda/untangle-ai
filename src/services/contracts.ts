import type { AgentEvent, CancellationTask, WorkspaceData, Scenario, Settings, Subscription, SubscriptionInput } from "@/types/domain";

export interface SubscriptionService {
  list(): Promise<Subscription[]>;
  getById(id: string): Promise<Subscription | undefined>;
  create(input: SubscriptionInput): Promise<Subscription>;
  update(id: string, input: SubscriptionInput): Promise<Subscription>;
  remove(id: string): Promise<void>;
}

export interface TaskService {
  startCancellation(subscriptionId: string, scenario: Scenario): Promise<CancellationTask>;
  getById(id: string): Promise<CancellationTask | undefined>;
  getEvents(id: string): Promise<AgentEvent[]>;
  pause(id: string): Promise<CancellationTask>;
  resume(id: string): Promise<CancellationTask>;
  approve(id: string, approvalId: string): Promise<CancellationTask>;
}

export interface DemoTaskService extends TaskService {
  simulateLogin(id: string): Promise<CancellationTask>;
  exit(id: string): Promise<CancellationTask>;
  decline(id: string, approvalId: string): Promise<CancellationTask>;
}

export interface WorkspaceService {
  load(selected?: string, signal?: AbortSignal): Promise<WorkspaceData>;
  updateSettings(settings: Partial<Omit<Settings, "email">>): Promise<void>;
  reset(): Promise<void>;
}
