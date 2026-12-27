import { fireEvent, render, screen } from "@testing-library/react";
import SiteFooter from "@/components/site/SiteFooter";
import ArticleBody from "@/components/site/ArticleBody";
import NewsletterLink from "@/components/site/NewsletterLink";
import NewsletterSignup from "@/components/site/NewsletterSignup";
import { publicApi, PublicApiError } from "@/lib/publicApi";

afterEach(() => vi.restoreAllMocks());

it("links the blog and newsletter from the footer", () => {
  render(<SiteFooter />);
  expect(screen.getByRole("link", { name: "Blog" })).toHaveAttribute("href", "/blog");
  expect(screen.getByRole("link", { name: "Newsletter" })).toHaveAttribute("href", "/newsletter");
});

it("loads uploaded images from the media address and drops unsafe links and HTML", () => {
  const { container } = render(<ArticleBody mediaBase="/api/public/media/" body={"![Pic](media:ab.png) [x](javascript:alert(1)) <script>1</script>"} />);
  expect(screen.getByAltText("Pic")).toHaveAttribute("src", "/api/public/media/ab.png");
  expect(container.querySelector("a")?.getAttribute("href") || "").toBe("");
  expect(container.querySelector("script")).toBeNull();
});

it("signs up and says a confirmation follows", async () => {
  const signup = vi.spyOn(publicApi, "newsletterSignup").mockResolvedValue({ ok: true });
  render(<NewsletterSignup />);
  fireEvent.change(screen.getByLabelText("Your email"), { target: { value: "ann@test.com" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign up" }));
  expect(await screen.findByText(/link to confirm your address/)).toBeInTheDocument();
  expect(signup).toHaveBeenCalledWith({ email: "ann@test.com", website: "" });
});

it("waits for a click before unsubscribing, and explains a dead link", async () => {
  const leave = vi.spyOn(publicApi, "newsletterUnsubscribe").mockRejectedValueOnce(new PublicApiError(404, "x")).mockResolvedValue({ ok: true });
  render(<NewsletterLink action="unsubscribe" token="t" />);
  expect(leave).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Unsubscribe" }));
  expect(await screen.findByText(/no longer valid/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Unsubscribe" }));
  expect(await screen.findByText(/You're unsubscribed/)).toBeInTheDocument();
});
