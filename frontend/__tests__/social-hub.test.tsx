import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Composer from "@/components/social/Composer";
import PostList from "@/components/social/PostList";
import { keyMessage } from "@/components/social/LiveBrowser";
import { monthGrid } from "@/components/social/CalendarView";
import { contentProblems, social, type SocialHubData, type SocialPlatform, type SocialPost } from "@/lib/social";

const plat = (key: string, over: Partial<SocialPlatform> = {}): SocialPlatform => ({
  key, label: key, max_chars: 3000, max_images: 9, media_required: false, allow_images: true, allow_video: true,
  needs_title: false, page_hint: "", login_hint: "", ...over,
});
const hub: SocialHubData = {
  platforms: [plat("linkedin"), plat("x", { label: "X", max_chars: 10 }), plat("tiktok", { media_required: true, allow_images: false, max_images: 0 })],
  accounts: [
    { id: 1, platform: "linkedin", name: "LI", page_url: null, status: "connected", publish_mode: "auto", session_saved_at: null, last_published_at: null },
    { id: 2, platform: "x", name: "EX", page_url: null, status: "connected", publish_mode: "auto", session_saved_at: null, last_published_at: null },
  ],
  paused: false,
  browser: { online: true, session: null },
};
const post = (status: SocialPost["deliveries"][0]["status"]): SocialPost => ({
  id: 5, title: null, body: "Hello", link: null, media: [], status: "done", scheduled_at: "2026-12-01T10:00:00Z", created_at: null,
  deliveries: [{ id: 9, account_id: 1, body_override: null, status, detail: "why", external_url: null, attempts: 1, finished_at: null, submitted: true }],
});

afterEach(() => vi.restoreAllMocks());

describe("composer", () => {
  it("blocks posting until each account's text fits, then sends the override", async () => {
    const save = vi.spyOn(social, "savePost").mockResolvedValue(post("pending"));
    const onSaved = vi.fn();
    render(<Composer hub={hub} post={null} onSaved={onSaved} onOpenAccounts={() => {}} />);
    await userEvent.type(screen.getByLabelText("Post text"), "A longer hello");
    expect(screen.getByRole("button", { name: "Post now" })).toBeDisabled();
    expect(screen.getByText(/4 characters over/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "EX" }));
    const box = screen.getByLabelText("Text for EX");
    await userEvent.clear(box);
    await userEvent.type(box, "Hi");
    await userEvent.click(screen.getByRole("button", { name: "Post now" }));
    expect(save).not.toHaveBeenCalled(); // asks first
    await userEvent.click(screen.getAllByRole("button", { name: "Post now" }).pop()!);
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(save.mock.calls[0][1]).toMatchObject({
      body: "A longer hello", action: "publish",
      targets: [{ account_id: 1, body: null }, { account_id: 2, body: "Hi" }],
    });
  });

  it("counts characters like the server and applies media rules", () => {
    expect(contentProblems(hub.platforms[1], "🚀".repeat(10), "", [])).toEqual([]);
    expect(contentProblems(hub.platforms[2], "a", "", [])).toEqual(["needs a video"]);
    expect(contentProblems(hub.platforms[2], "a", "", [{ id: "x", kind: "image" }])).toEqual(["only takes video"]);
  });
});

describe("posts", () => {
  const props = { hub, focus: null, onEdit: vi.fn(), onCompose: vi.fn(), onFinish: vi.fn(), onWatch: vi.fn() };
  let retry: MockInstance<typeof social.retry>;
  beforeEach(() => {
    retry = vi.spyOn(social, "retry").mockResolvedValue(post("pending"));
  });
  const act = async (fn: () => Promise<unknown>) => void (await fn());

  it("warns before retrying a post that may already be up", async () => {
    render(<PostList {...props} act={act} posts={[post("unconfirmed")]} />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /post again/ }));
    expect(retry).toHaveBeenCalledWith(9);
  });

  it("retries a failed post directly", async () => {
    render(<PostList {...props} act={act} posts={[post("failed")]} />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledWith(9);
  });
});

describe("live view keys", () => {
  const key = (k: string, m = {}) => keyMessage({ key: k, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...m });
  it("maps typing, shortcuts and paste", () => {
    expect(key("a")).toEqual({ t: "text", s: "a" });
    expect(key("Tab", { shiftKey: true })).toEqual({ t: "key", k: "Shift+Tab" });
    expect(key("a", { metaKey: true })).toEqual({ t: "key", k: "Control+a" });
    expect(key("v", { ctrlKey: true })).toBeNull();
    expect(key("@", { ctrlKey: true, altKey: true })).toEqual({ t: "text", s: "@" });
    expect(key("Shift")).toBeNull();
  });
});

it("calendar grid starts on Monday and covers the month", () => {
  const g = monthGrid(2026, 10);
  expect(g[0].getDay()).toBe(1);
  expect(g.some((d) => d.getMonth() === 10 && d.getDate() === 30)).toBe(true);
});
