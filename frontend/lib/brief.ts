/**
 * Live feedback on a prompt while it is typed. Four things reliably give a
 * model more to work with, so the meter only moves when one is really there.
 */
export type Brief = { score: number; label: string; hint: string | null };

const WHY = /\b(for \w+|because|so that|audience|customers?|clients?|readers?|beginners?|my|our)\b/i;
const SHAPE =
  /\b(table|list|bullets?|steps?|emails?|posts?|copy|html|files?|questions?|budget|forecast|code|function|script|json|csv|summary|outline|report|page|plan|paragraphs?|words?|sentences?|short|long|tone|format|tests?|api|app|chart|draft|compare)\b/i;

const LABELS = ["", "Good start", "Taking shape", "Nearly there", "Excellent brief"];

export function readBrief(text: string): Brief {
  const words = text.trim().split(/\s+/).filter(Boolean).length;
  if (words < 3) return { score: 0, label: "", hint: null };
  const checks: Array<[boolean, string]> = [
    [true, ""],
    [SHAPE.test(text), "Say what you want back: a table, an email, working code"],
    [WHY.test(text), "Say who or what it is for"],
    [words >= 16, "Add one more detail that matters to you"],
  ];
  const score = checks.filter(([ok]) => ok).length;
  return { score, label: LABELS[score], hint: checks.find(([ok]) => !ok)?.[1] ?? null };
}
