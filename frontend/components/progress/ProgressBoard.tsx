"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowRight, CalendarCheck, Flame, FolderPlus, Layers, Lock, Trophy, Zap, type LucideIcon } from "lucide-react";
import Ring from "@/components/progress/Ring";
import WeekDots from "@/components/progress/WeekDots";
import Card from "@/components/ui/Card";
import Spinner from "@/components/ui/Spinner";
import { GOALS, MILESTONES, levelShare, nextUp, plural, useProgress, useWeeklyGoal, weekTotal, type Milestone, type Progress } from "@/lib/progress";

const WEEKS = 26;

export default function ProgressBoard({ userId }: { userId: number }) {
  const p = useProgress(userId);
  const [goal, setGoal] = useWeeklyGoal();
  if (!p) return <div className="flex justify-center py-20"><Spinner /></div>;
  const week = weekTotal(p);
  const earned = p.milestones.filter((m) => m.earned).length;
  // The closest one to finishing goes first; earned ones stay as the collection.
  const milestones = [...p.milestones].sort((a, b) => Number(a.earned) - Number(b.earned) || b.value / b.target - a.value / a.target);

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-5">
        <section className="tile tone-violet flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:p-8 lg:col-span-3" aria-label="Level">
          <Ring share={levelShare(p)} size={168} stroke={14} label={`Progress to level ${p.level.number + 1}`}>
            <span className="block text-[58px] font-semibold leading-none tracking-[-0.05em] tabular-nums">{p.level.number}</span>
            <span className="text-[13px] text-[var(--text-secondary)]">level</span>
          </Ring>
          <div className="min-w-0">
            <h2 className="text-[30px] font-semibold leading-[1.1] tracking-[-0.035em]">{nextUp(p)}</h2>
            <p className="mt-2 text-[15px] text-[var(--text-secondary)]">
              {p.total ? `${plural(p.total, "task")} finished so far.` : "Every finished task counts. The first one takes you to level 2."}
            </p>
            <Link href="/chat" className="btn-primary press mt-5 inline-flex h-11 items-center gap-2 rounded-xl px-5 text-[14.5px] font-semibold text-white">
              Build something <ArrowRight size={16} />
            </Link>
          </div>
        </section>

        <section className="tile tone-cyan flex flex-col justify-between gap-5 p-6 lg:col-span-2" aria-label="This week">
          <div>
            <h2 className="text-[14px] font-medium tracking-normal text-[var(--text-secondary)]">This week</h2>
            <p className="mt-1 text-[36px] font-semibold leading-none tracking-[-0.04em] tabular-nums">
              {week}<span className="text-[20px] text-[var(--text-secondary)]"> of {goal}</span>
            </p>
            <div className="meter mt-4" role="progressbar" aria-label="Weekly goal" aria-valuemin={0} aria-valuemax={goal} aria-valuenow={Math.min(week, goal)}>
              <span style={{ width: `${Math.min(100, (week / goal) * 100)}%` }} />
            </div>
          </div>
          <WeekDots progress={p} />
          <div className="flex items-center justify-between gap-3 text-[13px]">
            <span id="goal-label" className="text-[var(--text-secondary)]">Your weekly goal</span>
            <div className="flex gap-1" role="radiogroup" aria-labelledby="goal-label">
              {GOALS.map((n) => (
                <button key={n} type="button" role="radio" aria-checked={goal === n} onClick={() => setGoal(n)}
                  className={`press h-9 min-w-9 rounded-lg px-2.5 font-semibold tabular-nums ${goal === n ? "bg-[#22d3ee] text-[#04202a]" : "bg-[rgba(148,170,230,0.1)] text-[var(--text-secondary)] hover:text-[var(--text)]"}`}>
                  {n}
                </button>
              ))}
            </div>
          </div>
        </section>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <Record tone="amber" icon={Flame} label="Days in a row" value={String(p.streak.current)}
          hint={p.streak.best > p.streak.current ? `Your best is ${p.streak.best}` : "One day off a week never breaks it"} />
        <Record tone="green" icon={CalendarCheck} label="Best day" value={p.best_day ? plural(p.best_day.count, "task") : "–"}
          hint={p.best_day ? longDate(p.best_day.day) : "Your record will show up here"} />
        <Record tone="blue" icon={Layers} label="Models picked for you" value={String(p.models_used)}
          hint={p.models_used ? "Chosen by comparing scores, speed and cost" : "None connected yet"} />
      </div>

      <Card>
        <Activity progress={p} />
      </Card>

      <section aria-label="Milestones">
        <div className="mb-3 flex items-baseline justify-between gap-3 px-1 pt-2">
          <h2 className="text-[19px] font-semibold tracking-[-0.02em]">Milestones</h2>
          <p className="text-[13px] tabular-nums text-[var(--text-secondary)]">{earned} of {p.milestones.length} earned</p>
        </div>
        <ul className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
          {milestones.map((m) => <MilestoneTile key={m.id} m={m} />)}
        </ul>
      </section>
    </div>
  );
}

function longDate(day: string) {
  return new Date(`${day}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

function Record({ tone, icon: Icon, label, value, hint }: { tone: string; icon: LucideIcon; label: string; value: string; hint: string }) {
  return (
    <div className={`tile tone-${tone} flex items-center gap-4 p-5`}>
      <span className="chip-icon h-11 w-11 rounded-2xl" aria-hidden="true"><Icon size={19} /></span>
      <div className="min-w-0">
        <p className="text-[13px] font-medium text-[var(--text-secondary)]">{label}</p>
        <p className="mt-0.5 text-[26px] font-semibold leading-tight tracking-[-0.03em] tabular-nums">{value}</p>
        <p className="mt-0.5 text-[12.5px] text-[var(--text-secondary)]">{hint}</p>
      </div>
    </div>
  );
}

const ICONS: Record<string, LucideIcon> = { streak: Flame, day: Zap, project: FolderPlus, models: Layers };

function MilestoneTile({ m }: { m: Milestone }) {
  const copy = MILESTONES[m.id];
  if (!copy) return null;
  const Icon = ICONS[m.id.split("_")[0]] ?? Trophy;
  return (
    <li className={`tone-${copy.tone} ${m.earned ? "tile" : "surface"} flex flex-col p-4`}>
      <div className="flex items-center justify-between">
        <span className={`${m.earned ? "chip-icon" : "inline-flex items-center justify-center bg-[rgba(148,170,230,0.1)] text-[var(--muted)]"} h-10 w-10 rounded-xl`} aria-hidden="true">
          {m.earned ? <Icon size={18} /> : <Lock size={16} />}
        </span>
        {m.earned ? null : <span className="text-[12.5px] tabular-nums text-[var(--text-secondary)]">{m.value} of {m.target}</span>}
      </div>
      <p className="mt-3 text-[15px] font-semibold tracking-[-0.01em]">{copy.title}</p>
      <p className="text-[12.5px] text-[var(--text-secondary)]">
        {m.earned ? (m.earned_at ? `Earned ${new Date(m.earned_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })}` : "Earned") : copy.how}
      </p>
      {m.earned ? null : <div className="meter mt-auto !h-[5px]" style={{ marginTop: 12 }}><span style={{ width: `${(m.value / m.target) * 100}%` }} /></div>}
    </li>
  );
}

const shade = (n: number) => (n === 0 ? "" : n === 1 ? "act-1" : n <= 3 ? "act-2" : n <= 6 ? "act-3" : "act-4");

/** Half a year of days, one column per week. */
function Activity({ progress: p }: { progress: Progress }) {
  const [hover, setHover] = useState<{ day: string; count: number } | null>(null);
  const weeks = useMemo(() => {
    const counts = new Map(p.activity.map((d) => [d.day, d.count]));
    const [y, m, d] = p.week[0].day.split("-").map(Number);
    return Array.from({ length: WEEKS }, (_, w) =>
      Array.from({ length: 7 }, (_, i) => {
        // UTC arithmetic on calendar dates, so daylight saving never skips a day.
        const day = new Date(Date.UTC(y, m - 1, d - (WEEKS - 1 - w) * 7 + i)).toISOString().slice(0, 10);
        return { day, count: counts.get(day) ?? 0, future: day > p.today_date };
      }),
    );
  }, [p]);
  const activeDays = weeks.flat().filter((d) => d.count).length;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-[15px] font-semibold">Your last six months</h2>
        <p className="text-[13px] tabular-nums text-[var(--text-secondary)]" aria-live="polite">
          {hover ? `${longDate(hover.day)}: ${plural(hover.count, "task")}` : `${plural(activeDays, "active day")}`}
        </p>
      </div>
      <div className="grid gap-[3px] sm:gap-1.5" style={{ gridTemplateColumns: `repeat(${WEEKS}, minmax(0, 1fr))` }} role="img" aria-label={`${plural(activeDays, "active day")} in the last six months`} onMouseLeave={() => setHover(null)}>
        {weeks.map((days, w) => (
          <div key={w} className="grid gap-[3px] sm:gap-1.5">
            {days.map((d) => (
              <span key={d.day} onMouseEnter={() => (d.future ? null : setHover(d))} className={`act block aspect-square ${shade(d.count)} ${d.future ? "opacity-30" : ""}`} />
            ))}
          </div>
        ))}
      </div>
      <div className="mt-3 flex items-center justify-end gap-1.5 text-[12px] text-[var(--muted)]" aria-hidden="true">
        Fewer {["", "act-1", "act-2", "act-3", "act-4"].map((c) => <span key={c} className={`act h-3 w-3 ${c}`} />)} More
      </div>
    </div>
  );
}
