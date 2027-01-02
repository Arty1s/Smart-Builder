import { render } from "@testing-library/react";
import { IntroBoot, IntroReel } from "@/components/site/landing/EngineIntro";
import { INTRO_SEEN_KEY, initLanding } from "@/components/site/landing/fx";
import { readFileSync } from "node:fs";

const html = document.documentElement;

function boot({ reduce = false } = {}) {
  window.matchMedia = ((q: string) => ({ matches: reduce && q.includes("reduce") })) as unknown as typeof window.matchMedia;
  const { container } = render(<IntroBoot />);
  // eslint-disable-next-line no-new-func
  new Function(container.querySelector("script")!.innerHTML)();
}

describe("landing: opening titles", () => {
  beforeEach(() => {
    html.className = "";
    sessionStorage.clear();
    location.hash = "";
  });

  it("plays in full once per session, then only the short version", () => {
    boot();
    expect(html).toHaveClass("lx-intro-play");
    expect(sessionStorage.getItem(INTRO_SEEN_KEY)).toBe("1");
    html.className = "";
    boot();
    expect(html).toHaveClass("lx-intro-quick");
    expect(html).not.toHaveClass("lx-intro-play");
  });

  it("stays out of the way for reduced motion and links to a section", () => {
    boot({ reduce: true });
    expect(html.className).toBe("");
    location.hash = "#how-it-works";
    boot();
    expect(html.className).toBe("");
  });

  it("never leaves the page hidden or unclickable when animations are unsupported", async () => {
    boot();
    const root = document.createElement("div");
    document.body.appendChild(root);
    const stop = initLanding(root);
    await new Promise((r) => setTimeout(r, 0));
    expect(html.className).toBe("");
    stop();
  });

  it("the reel travels exactly as many lines as it has names", () => {
    const { container } = render(<IntroReel />);
    const css = readFileSync("app/landing.css", "utf8");
    const lines = Number(/--reel-from: calc\(var\(--reel-pitch\) \* (\d+)\)/.exec(css)![1]);
    expect(container.querySelectorAll(".lx-reel span")).toHaveLength(lines);
  });
});
