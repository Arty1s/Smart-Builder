import { afterEach, describe, expect, it, vi,  } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Composer from "@/components/social/Composer";
import PostList from "@/components/social/PostList";
import { keyMessage } from "@/components/social/LiveBrowser";
import { monthGrid } from "@/components/social/CalendarView";
import { contentProblems, isDue, postingUrl, social, type SocialHubData, type SocialPlatform, type SocialPost } from "@/lib/social";

const plat = (key: string, over: Partial<SocialPlatform> = {}): SocialPlatform => ({
  key, label: key, max_chars: 3000, max_images: 9, media_required: false, allow_images: true, allow_video: true,
  needs_title: false, page_hint: "", login_hint: "", ...over,
});
const hub: SocialHubData = {
  platforms: [plat("linkedin"), plat("x", { label: "X", max_chars: 10 }), plat("tiktok", { media_required: true, allow_images: false, max_images: 0 })],
  accounts: [
    { id: 1, platform: "linkedin", name: "LI", page_url: null, status: "connected", session_saved_at: null, last_published_at: null },
    { id: 2, platform: "x", name: "EX", page_url: null, status: "connected", session_saved_at: null, last_published_at: null },
  ],
  browser: { online: true, session: null },
};
const post = (status: SocialPost["deliveries"][0]["status"]): SocialPost => ({
  id: 5, title: null, body: "Hello", link: null, media: [], status: "scheduled", scheduled_at: "2026-12-01T10:00:00Z", created_at: null,
  deliveries: [{ id: 9, account_id: 1, body_override: null, status, finished_at: null }],
});

afterEach(() => vi.restoreAllMocks());

describe("composer", () => {
  it("blocks scheduling until each account's text fits, then sends the override", async () => {
    const save = vi.spyOn(social, "savePost").mockResolvedValue(post("pending"));
    const onSaved = vi.fn();
    render(<Composer hub={hub} post={null} onSaved={onSaved} onOpenAccounts={() => {}} />);
    await userEvent.type(screen.getByLabelText("Post text"), "A longer hello");
    expect(screen.getByRole("button", { name: "Get it ready now" })).toBeDisabled();
    expect(screen.getByText(/4 characters over/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "EX" }));
    const box = screen.getByLabelText("Text for EX");
    await userEvent.clear(box);
    await userEvent.type(box, "Hi");
    await userEvent.click(screen.getByRole("button", { name: "Get it ready now" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(save.mock.calls[0][1]).toMatchObject({
      body: "A longer hello", action: "now",
      targets: [{ account_id: 1, body: null }, { account_id: 2, body: "Hi" }],
    });
  });

  it("counts characters like the server and applies media rules", () => {
    expect(contentProblems(hub.platforms[1], "🚀".repeat(10), "", [])).toEqual([]);
    expect(contentProblems(hub.platforms[2], "a", "", [])).toEqual(["needs a video"]);
    expect(contentProblems(hub.platforms[2], "a", "", [{ id: "x", kind: "image" }])).toEqual(["only takes video"]);
  });
});

describe("due posts", () => {
  it("copies the text, opens the site, and waits for the person to say it is posted", async () => {
    const user = userEvent.setup();
    const resolve = vi.spyOn(social, "resolve").mockResolvedValue(post("published"));
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const act = async (fn: () => Promise<unknown>) => void (await fn());
    render(<PostList hub={hub} focus={null} onEdit={vi.fn()} onCompose={vi.fn()} onFinish={vi.fn()} act={act} posts={[post("pending")]} />);
    await user.click(screen.getByRole("button", { name: "Copy text and open" }));
    expect(open.mock.calls[0][0]).toBe("https://www.linkedin.com/feed/?shareActive=true");
    expect(await navigator.clipboard.readText()).toBe("Hello");
    expect(resolve).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "I posted it" }));
    expect(resolve).toHaveBeenCalledWith(9, "published");
  });

  it("knows what is due and where to post it", () => {
    expect(isDue(post("pending"))).toBe(true);
    expect(isDue(post("skipped"))).toBe(false);
    expect(isDue({ ...post("pending"), scheduled_at: new Date(Date.now() + 6e4).toISOString() })).toBe(false);
    expect(isDue({ ...post("pending"), status: "draft" })).toBe(false);
    const li = { ...hub.accounts[0], page_url: "https://www.linkedin.com/company/123" };
    expect(postingUrl(li, "")).toBe("https://www.linkedin.com/company/123/admin/page-posts/published/?share=true");
    expect(postingUrl(hub.accounts[1], "a & b")).toBe("https://x.com/intent/post?text=a%20%26%20b");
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
