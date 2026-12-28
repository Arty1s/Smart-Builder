"use client";

import Link from "next/link";
import { ArrowRight, Check, CircleAlert, Flame } from "lucide-react";
import Ring from "@/components/progress/Ring";
import WeekDots from "@/components/progress/WeekDots";
import { levelShare, nextUp, plural, useWeeklyGoal, weekTotal, type Progress } from "@/lib/progress";

const SETUP: Record<string, { label: string; href?: string }> = {
  account: { label: "Create your account" },
  first_task: { label: "Finish your first task" },
  project: { label: "Start a project", href: "/projects" },
  instructions: { label: "Tell a project how you like things done", href: "/projects" },
  second_day: { label: "Come back and build on another day" },
};

/** Below the composer: where you were, and how far you have come. */
export default function HomeBoard({ progress: p }: { progress: Progress }) {
  const [goal] = useWeeklyGoal();
  const week = weekTotal(p);
  const setupDone = p.setup.filter((s) => s.done).length;
  const settled = setupDone === p.setup.length;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {settled || p.recent_chats.length ? <Resume progress={p} /> : <Setup progress={p} done={setupDone} />}
      <section className="tile tone-violet flex flex-col justify-between gap-5 p-5" aria-label="Your momentum">
        <div className="flex items-center gap-4">
          <Ring share={levelShare(p)} size={76} stroke={7} label={`Progress to level ${p.level.number + 1}`}>
            <span className="block text-[24px] font-semibold leading-none tabular-nums">{p.level.number}</span>
            <span className="text-[10.5px] text-[var(--text-secondary)]">level</span>
          </Ring>
          <div className="min-w-0">
            <p className="text-[19px] font-semibold leading-snug tracking-[-0.02em]">{nextUp(p)}</p>
            <p className="mt-0.5 text-[13px] text-[var(--text-secondary)]">
              {week >= goal ? `Weekly goal reached: ${plural(week, "task")} done` : `${week} of ${goal} tasks this week`}
            </p>
            {p.streak.current > 1 ? (
              <p className="mt-1 flex items-center gap-1.5 text-[13px] font-medium text-[#fcd34d]">
                <Flame size={14} /> {plural(p.streak.current, "day")} in a row
              </p>
            ) : null}
          </div>
        </div>
        <WeekDots progress={p} />
      </section>
      {!settled && p.recent_chats.length ? <div className="lg:col-span-2"><Setup progress={p} done={setupDone} wide /></div> : null}
    </div>
  );
}

function Resume({ progress }: { progress: Progress }) {
  const [last, ...others] = progress.recent_chats;
  if (!last) {
    return (
      <section className="tile tone-blue flex flex-col justify-center p-5">
        <p className="text-[19px] font-semibold tracking-[-0.02em]">Your next chat lands here</p>
        <p className="mt-1 text-[13.5px] text-[var(--text-secondary)]">So you can pick it up again in one tap.</p>
      </section>
    );
  }
  const failed = last.status === "FAILED";
  return (
    <section className="tile tone-blue flex flex-col p-5" aria-label="Pick up where you left off">
      <p className="text-[13px] font-medium text-[var(--text-secondary)]">Pick up where you left off</p>
      <Link href={`/chat?conversationId=${last.conversation_id}`} className="press group mt-1.5 block flex-1 rounded-lg">
        <span className="flex items-start justify-between gap-3">
          <span className="line-clamp-2 text-[19px] font-semibold leading-snug tracking-[-0.02em]">{last.title}</span>
          <span className="chip-icon h-9 w-9 rounded-full transition-transform group-hover:translate-x-0.5" aria-hidden="true"><ArrowRight size={17} /></span>
        </span>
        <span className="mt-1.5 flex items-center gap-1.5 text-[13px] text-[var(--text-secondary)]">
          {failed ? <CircleAlert size={14} className="shrink-0 text-[var(--warning)]" /> : null}
          <span className="line-clamp-1">{failed ? "The last request didn't finish. Try it again." : last.last_prompt}</span>
        </span>
      </Link>
      {others.length ? (
        <ul className="mt-4 space-y-0.5 border-t border-[var(--hairline)] pt-2.5">
          {others.map((c) => (
            <li key={c.conversation_id}>
              <Link href={`/chat?conversationId=${c.conversation_id}`} className="-mx-2 flex items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-[13.5px] text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text)]">
                <span className="truncate">{c.title}</span>
                <ArrowRight size={14} className="shrink-0 opacity-60" />
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function Setup({ progress, done, wide = false }: { progress: Progress; done: number; wide?: boolean }) {
  const next = progress.setup.find((s) => !s.done)?.id;
  return (
    <section className="tile tone-green p-5" aria-label="Getting started">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-[17px] font-semibold tracking-[-0.02em]">{done === 1 ? "You’ve already started" : "Getting set up"}</p>
        <p className="text-[13px] tabular-nums text-[var(--text-secondary)]">{done} of {progress.setup.length}</p>
      </div>
      <div className="meter mt-3"><span style={{ width: `${(done / progress.setup.length) * 100}%` }} /></div>
      <ul className={`mt-4 gap-x-6 gap-y-2 text-[13.5px] ${wide ? "grid sm:grid-cols-2 lg:grid-cols-3" : "space-y-2"}`}>
        {progress.setup.map(({ id, done: ok }) => {
          const { label, href } = SETUP[id] ?? { label: id };
          return (
            <li key={id} className="flex items-center gap-2.5">
              <span className={`week-dot flex h-5 w-5 shrink-0 items-center justify-center rounded-full ${ok ? "is-lit" : ""} ${id === next ? "is-today" : ""}`} aria-hidden="true">
                {ok ? <Check size={11} strokeWidth={3.5} /> : null}
              </span>
              <span className="sr-only">{ok ? "Done: " : "To do: "}</span>
              {ok ? <span className="text-[var(--muted)]">{label}</span> : href ? <Link href={href} className="font-medium hover:underline">{label}</Link> : <span className="font-medium">{label}</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
