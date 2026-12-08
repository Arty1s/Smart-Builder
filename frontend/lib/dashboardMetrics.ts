import type { Execution } from "@/lib/types";

export function countCompletedExecutions(executions: Execution[]): number {
  return executions.filter((e) => e.status === "COMPLETED").length;
}

export const countCompleted = countCompletedExecutions;