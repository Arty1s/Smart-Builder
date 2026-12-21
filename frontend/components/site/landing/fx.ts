/**
 * Landing page motion, kept framework-free so the page stays a thin React
 * shell: the engine boot intro, scroll reveals, the scroll-driven aura,
 * word-by-word statement lighting, the live pipeline and number counters.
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

  /* ---------------- Reveal on scroll ---------------- */
  const revealEls = Array.from(root.querySelectorAll<HTMLElement>("[data-reveal]"));
  const liveEls = Array.from(root.querySelectorAll<HTMLElement>("[data-live]"));
  if (reduce || !("IntersectionObserver" in win)) {
    revealEls.forEach((el) => el.classList.add("is-in"));
    liveEls.forEach((el) => el.classList.add("is-live"));
  } else {
    const revealObs = new IntersectionObserver(
      (entries) => {
        for (const en of entries) {
          if (en.isIntersecting) {
            en.target.classList.add("is-in");
            revealObs.unobserve(en.target);
          }
        }
      },
      { rootMargin: "0px 0px -12% 0px", threshold: 0.12 },
    );
    revealEls.forEach((el) => revealObs.observe(el));
    const liveObs = new IntersectionObserver(
      (entries) => {
        for (const en of entries) en.target.classList.toggle("is-live", en.isIntersecting);
      },
      { threshold: 0.25 },
    );
    liveEls.forEach((el) => liveObs.observe(el));
    cleanups.push(() => {
      revealObs.disconnect();
      liveObs.disconnect();
    });
  }

  /* ---------------- Counters ---------------- */
  const counters = Array.from(root.querySelectorAll<HTMLElement>("[data-count]"));
  if (counters.length && !reduce && "IntersectionObserver" in win) {
    const countObs = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        const el = en.target as HTMLElement;
        countObs.unobserve(el);
        const to = parseFloat(el.dataset.count || "0");
        const dec = (el.dataset.count || "").split(".")[1]?.length ?? 0;
        const pre = el.dataset.prefix || "";
        const suf = el.dataset.suffix || "";
        const t0 = win.performance.now();
        const step = (now: number) => {
          const t = Math.min(1, (now - t0) / 1400);
          const e = 1 - Math.pow(1 - t, 3);
          el.textContent = pre + (to * e).toFixed(dec) + suf;
          if (t < 1) win.requestAnimationFrame(step);
        };
        win.requestAnimationFrame(step);
      }
    }, { threshold: 0.6 });
    counters.forEach((el) => countObs.observe(el));
    cleanups.push(() => countObs.disconnect());
  }

  /* ---------------- Scroll-driven aura and statement ---------------- */
  const words = Array.from(root.querySelectorAll<HTMLElement>("[data-words]"));
  let ticking = false;
  const onScroll = () => {
    if (ticking) return;
    ticking = true;
    win.requestAnimationFrame(() => {
      ticking = false;
      const max = Math.max(1, doc.documentElement.scrollHeight - win.innerHeight);
      const p = Math.min(1, Math.max(0, win.scrollY / max));
      root.style.setProperty("--p", p.toFixed(4));
      for (const block of words) {
        const r = block.getBoundingClientRect();
        // 0 when the block's top hits 85% of the viewport, 1 at 35%.
        const local = (win.innerHeight * 0.85 - r.top) / (win.innerHeight * 0.5 + r.height * 0.5);
        const spans = block.querySelectorAll<HTMLElement>(".lx-w");
        const lit = Math.max(0, Math.min(1, local)) * spans.length;
        spans.forEach((s, i) => s.classList.toggle("is-lit", i < lit));
      }
    });
  };
  if (!reduce) {
    win.addEventListener("scroll", onScroll, { passive: true });
    win.addEventListener("resize", onScroll);
    cleanups.push(() => {
      win.removeEventListener("scroll", onScroll);
      win.removeEventListener("resize", onScroll);
    });
  } else {
    words.forEach((b) => b.querySelectorAll(".lx-w").forEach((s) => s.classList.add("is-lit")));
  }
  onScroll();

  /* ---------------- Hero spotlight follows the pointer ---------------- */
  const hero = root.querySelector<HTMLElement>("[data-hero]");
  if (hero && !reduce) {
    const onMove = (e: PointerEvent) => {
      const r = hero.getBoundingClientRect();
      hero.style.setProperty("--mx", `${(((e.clientX - r.left) / r.width) * 100).toFixed(1)}%`);
      hero.style.setProperty("--my", `${(((e.clientY - r.top) / r.height) * 100).toFixed(1)}%`);
    };
    hero.addEventListener("pointermove", onMove);
    cleanups.push(() => hero.removeEventListener("pointermove", onMove));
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
