export const currencies = ["GBP", "USD", "EUR"] as const;
export const cycles = ["weekly", "monthly", "quarterly", "yearly"] as const;
export const categories = ["Entertainment", "Productivity", "Lifestyle", "Storage", "Other"] as const;
export const icons = ["play", "music", "layers", "cloud", "pen", "fitness", "book", "box"] as const;
export const colors = ["violet", "indigo", "mint", "sky", "rose", "amber", "slate"] as const;

export type Currency = typeof currencies[number];
export type BillingCycle = typeof cycles[number];
export type SubscriptionCategory = typeof categories[number];
export type SubscriptionStatus = "active" | "cancelled";

export interface SubscriptionInput {
  provider: string;
  plan: string;
  website: string;
  category: SubscriptionCategory;
  amount: number;
  currency: Currency;
  cycle: BillingCycle;
  nextBilling: string;
  reminder: string;
  notes: string;
  autoRenew: boolean;
  icon: typeof icons[number];
  color: typeof colors[number];
}

export interface Subscription extends SubscriptionInput {
  id: string;
  status: SubscriptionStatus;
  createdAt: string;
  updatedAt: string;
  cancelledAt?: string;
}

export const scenarios = ["standard", "login", "confusing", "error"] as const;
export type Scenario = typeof scenarios[number];
export type AgentTaskStatus = "created" | "starting" | "running" | "waiting_for_login" | "waiting_for_approval" | "paused" | "verifying" | "completed" | "failed" | "cancelled";
export type BrowserStage = "account" | "login" | "membership" | "help" | "offer" | "receipt" | "error";
export interface AgentEvent { at: string; message: string; status: AgentTaskStatus }
export interface AgentApproval { id?: string; title: string; message: string }
export interface CancellationTask {
  id: string;
  subscriptionId: string;
  scenario: Scenario;
  status: AgentTaskStatus;
  pausedFrom?: "starting" | "running" | "verifying";
  stage: BrowserStage;
  approval?: AgentApproval;
  events: AgentEvent[];
}

export const activityTypes = ["added", "edited", "deleted", "attempt", "approved", "rejected", "completed", "failed", "exited"] as const;
export type ActivityType = typeof activityTypes[number];
export interface ActivityEvent { id: string; subscriptionId: string | null; provider: string; type: ActivityType; at: string; detail: string; savings?: { currency: Currency; annual: number } }
export interface Settings {
  name: string;
  email: string;
  currency: Currency;
  appearance: "light" | "dark" | "system";
  renewalAlerts: boolean;
  savingsAlerts: boolean;
  reminder: "" | "1" | "3" | "7" | "14";
}
export interface WorkspaceData {
  subscriptions: Subscription[];
  tasks: CancellationTask[];
  activities: ActivityEvent[];
  settings: Settings;
  mode: "account" | "demo";
  subscriptionActivity: ActivityEvent[];
  summary: { currency: Currency; activeCount: number; yearly: number; monthly: number; potential: number };
  history: { month: string; spend: number }[];
  simulatedAvoidedAnnualForecast: number;
  verifiedAvoidedAnnualForecast?: number;
}
