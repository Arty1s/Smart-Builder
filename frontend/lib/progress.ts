import { useEffect, useSyncExternalStore } from "react";
import { api } from "./api";

/** Counted by the server from the user's own finished runs (backend/app/api/progress.py). */
export type Milestone = { id: string; value: number; target: number; earned: boolean; earned_at: string | null };
export type RecentChat = { conversation_id: number; title: string; last_prompt: string; status: string; at: string };
export type Progress = {
  total: number;
  today: number;
  today_date: string;
  week: Array<{ day: string; count: number; future: boolean }>;
  activity: Array<{ day: string; count: number }>;
  streak: { current: number; best: number; active_today: boolean };
  best_day: { day: string; count: number } | null;
  level: { number: number; floor: number; next: number };
  models_used: number;
  milestones: Milestone[];
  setup: Array<{ id: string; done: boolean }>;
  recent_chats: RecentChat[];
};

export type Receipt = {
  execution_id: number;
  status: string;
  /** True when Skept's stand-in wrote the answer, whichever model was picked. */
  simulated: boolean;
  model: { name: string; provider: string } | null;
  chosen_by: "skept" | "you";
  considered: number;
  ranking: Array<{ name: string; score: number; picked: boolean }>;
  reasons: string[];
  category: string | null;
  seconds: number | null;
  cost_usd: number | null;
  task_number: number;
};

export const getReceipt = (executionId: number) => api.get<Receipt>(`/executions/${executionId}/receipt`);

export const MILESTONES: Record<string, { title: string; how: string; tone: string }> = {
  tasks_1: { title: "First one done", how: "Finish a task", tone: "blue" },
  tasks_10: { title: "Ten down", how: "Finish 10 tasks", tone: "cyan" },
  tasks_50: { title: "Fifty strong", how: "Finish 50 tasks", tone: "violet" },
  tasks_100: { title: "The hundred", how: "Finish 100 tasks", tone: "pink" },
  tasks_500: { title: "Five hundred", how: "Finish 500 tasks", tone: "amber" },
  streak_3: { title: "Three in a row", how: "Build 3 days running", tone: "amber" },
  streak_7: { title: "Full week", how: "Build 7 days running", tone: "pink" },
  streak_30: { title: "Thirty days", how: "Build 30 days running", tone: "violet" },
  day_5: { title: "Big day", how: "Finish 5 tasks in one day", tone: "green" },
  project_1: { title: "Something of your own", how: "Start a project", tone: "cyan" },
  models_3: { title: "Three minds", how: "Have 3 different models picked for you", tone: "blue" },
};

// --------------------------------------------------------------------------
// One shared copy, so the sidebar, home and progress page always agree.
// --------------------------------------------------------------------------
let current: Progress | null = null;
let owner: number | undefined;
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => void listeners.delete(fn);
};

/** Fetch the latest numbers. Keeps the old ones if the request fails. */
export async function refreshProgress(): Promise<Progress | null> {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const next = await api.get<Progress>(`/progress/me?tz=${encodeURIComponent(tz || "UTC")}`);
    if (next && Array.isArray(next.milestones)) {
      current = next;
      listeners.forEach((fn) => fn());
    }
  } catch {
    // Progress is a bonus; the page works without it.
  }
  return current;
}

export const currentProgress = () => current;

export function useProgress(userId: number | undefined): Progress | null {
  const progress = useSyncExternalStore(subscribe, currentProgress, () => null);
  useEffect(() => {
    if (!userId || owner === userId) return;
    owner = userId; // someone else signed in on this tab: never show the last person's numbers
    current = null;
    refreshProgress();
  }, [userId]);
  return owner === userId ? progress : null;
}

export type Win = { kind: "level" | "milestone"; title: string; detail: string; tone: string };

/** What the last run really unlocked. Empty most of the time, which is the point. */
export function winsBetween(before: Progress | null, after: Progress | null): Win[] {
  if (!before || !after) return [];
  const had = new Set(before.milestones.filter((m) => m.earned).map((m) => m.id));
  const wins: Win[] = after.milestones
    .filter((m) => m.earned && !had.has(m.id) && MILESTONES[m.id])
    .map((m) => ({ kind: "milestone", title: MILESTONES[m.id].title, detail: `Milestone: ${MILESTONES[m.id].how.toLowerCase()}`, tone: MILESTONES[m.id].tone }));
  if (after.level.number > before.level.number) {
    wins.push({
      kind: "level",
      title: `Level ${after.level.number}`,
      detail: `${after.total} tasks finished. Next level at ${after.level.next}.`,
      tone: "violet",
    });
  }
  return wins;
}

/** Share of the way from this level to the next, 0 to 1. */
export const levelShare = (p: Progress) => (p.total - p.level.floor) / Math.max(1, p.level.next - p.level.floor);

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Honest nudge: how far the next real thing is. */
export function nextUp(p: Progress): string {
  const left = p.level.next - p.total;
  return left === 1 ? `One more task to level ${p.level.number + 1}` : `${left} tasks to level ${p.level.number + 1}`;
}

// The weekly goal is the user's own choice, so it is a preference on this device.
const GOAL_KEY = "skept.weekly-goal";
export const GOALS = [3, 5, 10, 20];
const goalListeners = new Set<() => void>();
const readGoal = () => {
  try {
    const n = Number(window.localStorage.getItem(GOAL_KEY));
    return GOALS.includes(n) ? n : 5;
  } catch {
    return 5;
  }
};
export function useWeeklyGoal(): [number, (n: number) => void] {
  const goal = useSyncExternalStore(
    (fn) => {
      goalListeners.add(fn);
      return () => void goalListeners.delete(fn);
    },
    readGoal,
    () => 5,
  );
  return [
    goal,
    (n) => {
      try {
        window.localStorage.setItem(GOAL_KEY, String(n));
      } catch {}
      goalListeners.forEach((fn) => fn());
    },
  ];
}

export const weekTotal = (p: Progress) => p.week.reduce((sum, d) => sum + d.count, 0);
