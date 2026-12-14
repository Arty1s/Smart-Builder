// Central copy for execution modes. Keep values sent to the API unchanged.
export const EXECUTION_MODE_VALUES = [
  "SINGLE",
  "SAME_MODEL_MULTI",
  "MULTI_MODEL_MULTI",
  "AUTO",
] as const;

export type ExecutionModeValue = (typeof EXECUTION_MODE_VALUES)[number];

export const EXECUTION_MODE_DESCRIPTIONS: Record<string, string> = {
  SINGLE: "One model, direct execution.",
  SAME_MODEL_MULTI: "One AI model. Multiple specialized agents working together.",
  MULTI_MODEL_MULTI: "Different AI models selected for their strengths across your tasks.",
  AUTO: "Skept chooses the most appropriate execution strategy for your request.",
};

export const EXECUTION_MODE_LABELS: Record<string, string> = {
  SINGLE: "Single model",
  SAME_MODEL_MULTI: "Same-model agents",
  MULTI_MODEL_MULTI: "Multi-model agents",
  AUTO: "Automatic",
};

export function executionModeDescription(mode?: string | null): string {
  if (!mode) return "";
  return EXECUTION_MODE_DESCRIPTIONS[String(mode).toUpperCase()] ?? "";
}

export function executionModeLabel(mode?: string | null): string {
  if (!mode) return "";
  return EXECUTION_MODE_LABELS[String(mode).toUpperCase()] ?? String(mode);
}

export const EXECUTION_MODE_OPTIONS = EXECUTION_MODE_VALUES.map((value) => ({
  value,
  label: EXECUTION_MODE_LABELS[value],
  description: EXECUTION_MODE_DESCRIPTIONS[value],
}));
