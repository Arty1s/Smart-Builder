/**
 * Landing page motion, kept framework-free so the page stays a thin React
 * shell: the engine boot intro, the live pipeline (paused off screen) and
 * the typing placeholder. Nothing runs on scroll.
 *
 * Call `initLanding(root)` once the markup is mounted; it returns a cleanup.
 * Everything degrades to a static, fully visible page without JS and under
 * `prefers-reduced-motion`.
 */

export const INTRO_SEEN_KEY = "skept:intro-seen";

const STATUS = [
  "Booting routing engine",
  "Loading model graph",
  "Calibrating cost and quality scores",
  "Warming up agents",
  "Engine online",
];

export function initLanding(root: HTMLElement): () => void {
  const doc = root.ownerDocument;
  const win = doc.defaultView || window;
  const reduce = win.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const cleanups: Array<() => void> = [];
  const timers: number[] = [];

  /* ---------------- Engine intro ---------------- */
  const intro = root.querySelector<HTMLElement>("[data-intro]");
  const ready = () => {
    root.classList.add("lx-ready");
    doc.documentElement.classList.remove("lx-lock");
  };
  let seen = false;
  try {
    seen = win.sessionStorage.getItem(INTRO_SEEN_KEY) === "1";
  } catch {}

  if (!intro || reduce || seen) {
    intro?.remove();
    ready();
  } else {
    doc.documentElement.classList.add("lx-lock");
    const pct = intro.querySelector<HTMLElement>("[data-intro-pct]");
    const status = intro.querySelector<HTMLElement>("[data-intro-status]");
    const total = 2300;
    const start = win.performance.now();
    let raf = 0;
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      win.cancelAnimationFrame(raf);
      try {
        win.sessionStorage.setItem(INTRO_SEEN_KEY, "1");
      } catch {}
      if (pct) pct.textContent = "100";
      intro.classList.add("is-done");
      ready();
      timers.push(win.setTimeout(() => intro.remove(), 900));
    };
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / total);
      // Ease so the counter races, hesitates on "routing", then lands.
      const e = 1 - Math.pow(1 - t, 2.2);
      if (pct) pct.textContent = String(Math.round(e * 100)).padStart(2, "0");
      if (status) status.textContent = STATUS[Math.min(STATUS.length - 1, Math.floor(t * STATUS.length))];
      intro.style.setProperty("--t", t.toFixed(3));
      if (t >= 1) {
        timers.push(win.setTimeout(finish, 220));
        return;
      }
      raf = win.requestAnimationFrame(tick);
    };
    intro.classList.add("is-running");
    raf = win.requestAnimationFrame(tick);
    const skip = () => finish();
    intro.addEventListener("click", skip);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "Enter" || e.key === " ") finish();
    };
    win.addEventListener("keydown", onKey);
    cleanups.push(() => {
      win.cancelAnimationFrame(raf);
      intro.removeEventListener("click", skip);
      win.removeEventListener("keydown", onKey);
      doc.documentElement.classList.remove("lx-lock");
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
