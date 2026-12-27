import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import ContactForm from "@/components/site/ContactForm";
import { isPublicRoute } from "@/components/layout/AppShell";
import { guideMarkdown, guideSections, llmsTxt } from "@/lib/guide";
import { publicApi, PublicApiError } from "@/lib/publicApi";

vi.mock("next/navigation", () => ({ usePathname: () => "/about" }));

const SITE = "https://skept.test";
const hrefs = () => screen.getAllByRole("link").map((a) => a.getAttribute("href")!);

describe("site navigation", () => {
  it("keeps the header to the pages a first-time visitor needs", () => {
    render(<SiteNav />);
    expect(new Set(hrefs())).toEqual(
      new Set(["/", "/#how-it-works", "/pricing", "/about", "/contact", "/login", "/login?mode=register"]),
    );
  });

  it("puts the guide and legal pages in the footer, all without the app shell", () => {
    render(<SiteFooter />);
    expect(hrefs()).toEqual(expect.arrayContaining(["/guide", "/faq", "/legal", "/privacy", "/cookies", "/terms"]));
    for (const h of hrefs()) expect(isPublicRoute(h.replace(/[#?].*$/, "") || "/")).toBe(true);
    expect(isPublicRoute("/guides-internal")).toBe(false);
  });
});

describe("guide", () => {
  it("fills in the site address everywhere", () => {
    const md = guideMarkdown(SITE);
    expect(md).not.toContain("{{");
    expect(md).toContain(`${SITE}/api/api/v1/executions`);
    expect(llmsTxt(SITE)).toContain(`${SITE}/guide.md`);
  });

  it("has the sections other pages link to", () => {
    const ids = guideSections(SITE).map((s) => s.id);
    expect(ids).toEqual(expect.arrayContaining(["use-the-api", "what-skept-can-t-do-yet", "for-ai-assistants"]));
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe("contact form", () => {
  const fill = () => {
    fireEvent.change(screen.getByLabelText("Your email"), { target: { value: "ada@example.com" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Please delete my account." } });
    fireEvent.click(screen.getByLabelText("Privacy or my data"));
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  };
  afterEach(() => vi.restoreAllMocks());

  it("sends the message and confirms it", async () => {
    const send = vi.spyOn(publicApi, "contact").mockResolvedValue({ ok: true });
    render(<ContactForm />);
    fill();
    expect(await screen.findByText("Message sent.")).toBeInTheDocument();
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ email: "ada@example.com", topic: "privacy" }));
  });

  it("keeps the text and explains when sending fails", async () => {
    vi.spyOn(publicApi, "contact").mockRejectedValue(new PublicApiError(429, "slow down"));
    render(<ContactForm />);
    fill();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Try again in an hour"));
    expect(screen.getByLabelText("Message")).toHaveValue("Please delete my account.");
  });
});
