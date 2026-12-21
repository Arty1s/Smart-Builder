"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { ArrowRight, ArrowUp, Check, Cpu, Loader2, Sparkles } from "lucide-react";
import { PENDING_PROMPT_KEY } from "@/lib/pendingPrompt";
import { publicApi, PublicApiError, type RoutePreview, type TrialAnswer } from "@/lib/publicApi";

const MarkdownContent = dynamic(() => import("@/components/chat/MarkdownContent"), {
  ssr: false,
  loading: () => <p className="text-[var(--muted)]">Rendering…</p>,
});

const EXAMPLES = [
  "Refactor my checkout code and add tests",
  "Analyse the EV market in Europe and write a brief",
  "Turn these meeting notes into a project plan",
  "Compare three pricing strategies for my SaaS",
];

const CHIPS = ["Write a launch email", "Debug a Python error", "Research a market", "Plan a product launch"];

const MODE_LABEL: Record<string, string> = {
  SINGLE: "Single model",
  SAME_MODEL_MULTI: "Same-model agents",
  MULTI_MODEL_MULTI: "Multi-model agents",
};

const STEPS = ["Analyzing", "Planning", "Routing"];

type Phase = "idle" | "routing" | "done";
type TrialState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "ok"; data: TrialAnswer }
  | { kind: "limited" }
  | { kind: "unavailable" };

const pretty = (s: string | null | undefined) =>
  (s || "general").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export default function TryBox({ signedIn }: { signedIn: boolean }) {
  const router = useRouter();
  const [ask, setAsk] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [route, setRoute] = useState<RoutePreview | null>(null);
  const [routeError, setRouteError] = useState<string | null>(null);
  const [trial, setTrial] = useState<TrialState>({ kind: "idle" });
  const lastPrompt = useRef("");

  const goSignup = () => {
    try {
      if (lastPrompt.current || ask.trim()) sessionStorage.setItem(PENDING_PROMPT_KEY, lastPrompt.current || ask.trim());
    } catch {}
    router.push(signedIn ? "/chat" : "/login?mode=register");
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = ask.trim();
    if (text.length < 3) return;
    if (signedIn) {
      lastPrompt.current = text;
      goSignup();
      return;
    }
    lastPrompt.current = text;
    setPhase("routing");
    setRoute(null);
    setRouteError(null);
    setTrial({ kind: "loading" });

    publicApi
      .trial(text)
      .then((data) => setTrial({ kind: "ok", data }))
      .catch((err) =>
        setTrial({ kind: err instanceof PublicApiError && err.status === 429 ? "limited" : "unavailable" }),
      );

    try {
      const [r] = await Promise.all([publicApi.route(text), new Promise((ok) => setTimeout(ok, 900))]);
      setRoute(r as RoutePreview);
    } catch (err) {
      setRouteError(
        err instanceof PublicApiError && err.status === 429
          ? "You've tried the engine a lot this hour. Sign up to keep going."
          : "The engine is busy right now. Sign up and your task will be waiting.",
      );
    } finally {
      setPhase("done");
    }
  };

  const selected = route?.models.find((m) => m.selected) || route?.models[0];

  return (
    <div className="lx-try lx-enter" style={{ ["--d" as string]: 3 }}>
      <form onSubmit={submit} className="lx-ask">
        <label htmlFor="landing-ask" className="sr-only">
          Describe your task
        </label>
        <input
          id="landing-ask"
          value={ask}
          onChange={(e) => setAsk(e.target.value)}
          placeholder={EXAMPLES[0]}
          data-typer={EXAMPLES.join("|")}
          autoComplete="off"
          maxLength={2000}
        />
        <div className="lx-ask-row">
          <span className="lx-auto">
            <Sparkles size={14} /> {signedIn ? "Open in your workspace" : "Free trial run, no sign-up"}
          </span>
          <button type="submit" aria-label="Run" className="lx-send" disabled={phase === "routing"}>
            {phase === "routing" ? <Loader2 size={18} className="animate-spin" /> : <ArrowUp size={18} strokeWidth={2.4} />}
          </button>
        </div>
      </form>

      {phase === "idle" && (
        <div className="lx-chips">
          {CHIPS.map((c) => (
            <button key={c} type="button" onClick={() => setAsk(c)} className="lx-chip">
              {c}
            </button>
          ))}
        </div>
      )}

      {phase !== "idle" && (
        <div className="lx-run" aria-live="polite">
          {/* Engine decision */}
          <div className="lx-run-head">
            <Cpu size={15} /> Skept engine
            <ol className="lx-run-steps">
              {STEPS.map((s, i) => (
                <li key={s} className={phase === "done" ? "is-done" : ""} style={{ ["--i" as string]: i }}>
                  {phase === "done" ? <Check size={11} strokeWidth={3} /> : <span className="lx-run-dot" />}
                  {s}
                </li>
              ))}
            </ol>
          </div>

          {routeError && <p className="lx-run-note">{routeError}</p>}

          {route && (
            <div className="lx-run-decision">
              <div className="lx-run-tags">
                <span>
                  Task <b>{pretty(route.domain || route.category)}</b>
                </span>
                {route.complexity != null && (
                  <span>
                    Complexity <b>{route.complexity}/5</b>
                  </span>
                )}
                <span>
                  Mode <b>{MODE_LABEL[route.mode] || pretty(route.mode)}</b>
                </span>
                {route.needs_validation && (
                  <span>
                    <b>Validation on</b>
                  </span>
                )}
                {route.expected_cost_usd != null && route.candidate_count > 0 && (
                  <span>
                    Est. cost <b>${route.expected_cost_usd.toFixed(4)}</b>
                  </span>
                )}
              </div>
              {route.models.length > 0 ? (
                <ul className="lx-run-models">
                  {route.models.slice(0, 3).map((m) => (
                    <li key={m.model} className={m.selected ? "is-on" : ""}>
                      <span className="lx-run-model">{m.model}</span>
                      <span className="lx-run-bar">
                        <i style={{ width: `${Math.round(Math.min(1, Math.max(0.05, m.score)) * 100)}%` }} />
                      </span>
                      <span className="lx-run-score">{m.selected ? "Picked" : Math.round(m.score * 100)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="lx-run-note">
                  Skept read your task as {pretty(route.domain || route.category).toLowerCase()} work and would use{" "}
                  {(MODE_LABEL[route.mode] || "a single model").toLowerCase()}.
                </p>
              )}
              {selected && route.explanation && <p className="lx-run-why">{route.explanation.split(". Rejected")[0]}.</p>}
            </div>
          )}

          {/* Trial answer */}
          <div className="lx-run-answer">
            {trial.kind === "loading" && (
              <p className="lx-run-note">
                <Loader2 size={14} className="mr-1.5 inline animate-spin" /> Writing a free trial answer…
              </p>
            )}
            {trial.kind === "ok" && (
              <>
                <div className="lx-run-answer-head">
                  Trial answer <span>free model · {trial.data.model}</span>
                </div>
                <div className="lx-run-md">
                  <MarkdownContent content={trial.data.answer} />
                </div>
              </>
            )}
            {trial.kind === "limited" && (
              <p className="lx-run-note">You&apos;ve used today&apos;s free trial runs. Sign up to keep going with the full engine.</p>
            )}
            {trial.kind === "unavailable" && phase === "done" && (
              <p className="lx-run-note">Free trial answers are resting right now. Sign up and run this with the full engine.</p>
            )}
          </div>

          {phase === "done" && (
            <div className="lx-run-cta">
              <button type="button" onClick={goSignup} className="lx-btn lx-btn-primary">
                Run it with the full engine <ArrowRight size={16} />
              </button>
              <span>Free to start. Your task carries over.</span>
            </div>
          )}
          <p className="lx-run-fine">
            Trial answers come from a free model whose provider may use prompts to improve it. Don&apos;t paste anything private.
          </p>
        </div>
      )}
    </div>
  );
}
