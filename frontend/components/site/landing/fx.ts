/**
 * Landing page motion, kept framework-free so the page stays a thin React
 * shell: the end of the opening titles, the live pipeline (paused off screen)
 * and the typing placeholder. Nothing runs on scroll.
 *
 * Call `initLanding(root)` once the markup is mounted; it returns a cleanup.
 * Everything degrades to a static, fully visible page without JS and under
 * `prefers-reduced-motion`.
 */

export const INTRO_SEEN_KEY = "skept:intro-seen";

export function initLanding(root: HTMLElement): () => void {
  const doc = root.ownerDocument;
  const win = doc.defaultView || window;
  const reduce = win.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const cleanups: Array<() => void> = [];
  const timers: number[] = [];

  /* ---------------- Opening titles: skip and clean up ---------------- */
  const html = doc.documentElement;
  const endIntro = () => html.classList.remove("lx-intro-play", "lx-intro-quick", "lx-intro-hold");
  if (html.classList.contains("lx-intro-play") || html.classList.contains("lx-intro-quick")) {
    const anims = (root.getAnimations?.({ subtree: true }) ?? []).filter((a) =>
      (a as CSSAnimation).animationName?.startsWith("lx-in-"),
    );
    // Any input fast-forwards to the page instead of cutting to it.
    const skip = () => {
      html.classList.remove("lx-intro-hold");
      anims.forEach((a) => a.updatePlaybackRate(6));
    };
    const inputs = ["pointerdown", "keydown", "wheel", "touchmove"] as const;
    const unlisten = () => inputs.forEach((n) => win.removeEventListener(n, skip));
    inputs.forEach((n) => win.addEventListener(n, skip, { passive: true }));
    void Promise.allSettled(anims.map((a) => a.finished)).then(() => {
      unlisten();
      endIntro();
    });
    cleanups.push(() => {
      unlisten();
      // Left the page midway. (Strict mode also runs this, with the page still there.)
      win.setTimeout(() => {
        if (!root.isConnected) endIntro();
      }, 0);
    });
  }

  /* ---------------- Live pipeline: animate only while on screen ---------------- */
  const liveEls = Array.from(root.querySelectorAll<HTMLElement>("[data-live]"));
  const setLive = (el: HTMLElement, on: boolean) => {
    el.classList.toggle("is-live", on);
    el.querySelectorAll<SVGSVGElement>("svg").forEach((svg) => {
      try {
        if (on) svg.unpauseAnimations();
        else svg.pauseAnimations();
      } catch {}
    });
  };
  if (reduce || !("IntersectionObserver" in win)) {
    liveEls.forEach((el) => setLive(el, !reduce));
  } else {
    liveEls.forEach((el) => setLive(el, false));
    const liveObs = new IntersectionObserver(
      (entries) => {
        for (const en of entries) setLive(en.target as HTMLElement, en.isIntersecting);
      },
      { threshold: 0.1 },
    );
    liveEls.forEach((el) => liveObs.observe(el));
    cleanups.push(() => liveObs.disconnect());
  }

  /* ---------------- Typing placeholder in the ask box ---------------- */
  const ask = root.querySelector<HTMLInputElement | HTMLTextAreaElement>("[data-typer]");
  if (ask && !reduce) {
    const lines = (ask.dataset.typer || "").split("|").filter(Boolean);
    let li = 0;
    let ci = 0;
    let dir = 1;
    const type = () => {
      const line = lines[li] || "";
      ci += dir;
      ask.placeholder = line.slice(0, ci);
      let wait = dir > 0 ? 38 : 16;
      if (dir > 0 && ci >= line.length) {
        dir = -1;
        wait = 2200;
      } else if (dir < 0 && ci <= 0) {
        dir = 1;
        li = (li + 1) % lines.length;
        wait = 380;
      }
      timers.push(win.setTimeout(type, wait));
    };
    if (lines.length) timers.push(win.setTimeout(type, 1200));
  }

  return () => {
    timers.forEach((t) => win.clearTimeout(t));
    cleanups.forEach((c) => c());
  };
}
