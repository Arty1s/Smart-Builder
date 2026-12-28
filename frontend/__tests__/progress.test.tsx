import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readBrief } from "@/lib/brief";
import { IDEAS, shuffled } from "@/lib/ideas";
import { winsBetween, type Progress, type Receipt } from "@/lib/progress";
import IdeaDeck from "@/components/chat/IdeaDeck";
import HomeBoard from "@/components/progress/HomeBoard";
import RunReceipt from "@/components/progress/RunReceipt";

const get = vi.fn();
vi.mock("@/lib/api", () => ({ api: { get: (path: string) => get(path) } }));

const progress = (over: Partial<Progress> = {}): Progress => ({
  total: 6, today: 1, today_date: "2026-12-28",
  week: Array.from({ length: 7 }, (_, i) => ({ day: new Date(Date.UTC(2026, 11, 28 + i)).toISOString().slice(0, 10), count: i ? 0 : 1, future: i > 0 })),
  activity: [], streak: { current: 1, best: 1, active_today: true }, best_day: null,
  level: { number: 3, floor: 3, next: 7 }, models_used: 0,
  milestones: [{ id: "tasks_10", value: 6, target: 10, earned: false, earned_at: null }],
  setup: [{ id: "account", done: true }, { id: "first_task", done: true }, { id: "project", done: false }],
  recent_chats: [{ conversation_id: 4, title: "Launch plan", last_prompt: "Next step?", status: "FAILED", at: "2026-12-28T00:00:00Z" }],
  ...over,
});

const receipt = (over: Partial<Receipt> = {}): Receipt => ({
  execution_id: 9, status: "COMPLETED", simulated: false, model: { name: "Big One", provider: "Acme" }, chosen_by: "skept",
  considered: 3, ranking: [{ name: "Big One", score: 0.9, picked: true }, { name: "Small", score: 0.5, picked: false }],
  reasons: ["best_overall"], category: "coding", seconds: 4.2, cost_usd: 0.02, task_number: 7, ...over,
});

describe("prompt strength", () => {
  it("moves only when something useful was added", () => {
    expect(readBrief("hi there").score).toBe(0);
    expect(readBrief("make me something nice").score).toBe(1);
    expect(readBrief("make me a table").score).toBe(2);
    expect(readBrief("make a table for beginners").score).toBe(3);
  });
  it("rates every built-in idea as an excellent brief", () => {
    expect(IDEAS.filter((i) => readBrief(i.prompt).score < 4).map((i) => i.title)).toEqual([]);
  });
});

describe("wins", () => {
  it("celebrates only what changed", () => {
    const before = progress();
    expect(winsBetween(before, progress())).toEqual([]);
    expect(winsBetween(null, before)).toEqual([]);
    const after = progress({ total: 10, level: { number: 4, floor: 7, next: 15 }, milestones: [{ id: "tasks_10", value: 10, target: 10, earned: true, earned_at: null }] });
    expect(winsBetween(before, after).map((w) => w.title)).toEqual(["Ten down", "Level 4"]);
  });
});

describe("idea deck", () => {
  it("deals every idea once before repeating", () => {
    expect(new Set(shuffled(IDEAS)).size).toBe(IDEAS.length);
    const onPick = vi.fn();
    render(<IdeaDeck category="write" onPick={onPick} />);
    const seen = new Set<string>();
    const count = IDEAS.filter((i) => i.category === "write").length;
    for (let i = 0; i < count; i++) {
      fireEvent.click(screen.getByRole("button", { name: /Use this/ }));
      seen.add(onPick.mock.lastCall![0]);
      if (i < count - 1) fireEvent.click(screen.getByRole("button", { name: /Another/ }));
    }
    expect(seen.size).toBe(count);
  });
});

it("home shows the last chat, the next level and what is left to set up", () => {
  render(<HomeBoard progress={progress()} />);
  expect(screen.getByRole("link", { name: /Launch plan/ })).toHaveAttribute("href", "/chat?conversationId=4");
  expect(screen.getByText(/didn't finish/)).toBeInTheDocument();
  expect(screen.getByText("One more task to level 4")).toBeInTheDocument();
  expect(screen.getByText("2 of 3")).toBeInTheDocument();
});

describe("run receipt", () => {
  it("shows the pick and what it beat", async () => {
    get.mockResolvedValue(receipt());
    render(<RunReceipt executionId={9} />);
    expect(await screen.findByText("Skept picked Big One")).toBeInTheDocument();
    expect(screen.getByText("Compared with 2 other models for this task")).toBeInTheDocument();
    expect(screen.getByText("$0.02")).toBeInTheDocument();
    expect(screen.queryByText(/Test mode/)).toBeNull();
  });
  it("says so when a stand-in answered, and shows no cost", async () => {
    get.mockResolvedValue(receipt({ simulated: true }));
    render(<RunReceipt executionId={9} />);
    expect(await screen.findByText(/stand-in wrote this answer/)).toBeInTheDocument();
    expect(screen.queryByText("$0.02")).toBeNull();
  });
  it("stays away for a run that did not finish", async () => {
    get.mockResolvedValue(receipt({ status: "FAILED" }));
    const { container } = render(<RunReceipt executionId={9} />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
