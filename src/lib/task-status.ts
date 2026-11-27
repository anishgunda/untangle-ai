import type { AgentTaskStatus } from "@/types/domain";

export function isTerminal(status: AgentTaskStatus) {
  return status === "completed" || status === "failed" || status === "cancelled";
}

export function canAdvance(status: AgentTaskStatus) {
  return status === "starting" || status === "running" || status === "verifying";
}
