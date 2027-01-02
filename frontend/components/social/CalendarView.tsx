"use client";

import React, { useState } from "react";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import PlatformIcon from "@/components/social/PlatformIcon";
import Upcoming from "@/components/social/Upcoming";
import { canChange, daysFromToday, isDue, type SocialHubData, type SocialPost } from "@/lib/social";

/** Six Monday-first weeks that cover the month. */
export function monthGrid(year: number, month: number): Date[] {
  const offset = (new Date(year, month, 1).getDay() + 6) % 7;
  return Array.from({ length: 42 }, (_, i) => new Date(year, month, 1 - offset + i));
}

export default function CalendarView({
  hub,
  posts,
  onOpen,
  onAdd,
  onMove,
}: {
  hub: SocialHubData;
  posts: SocialPost[];
  onOpen: (p: SocialPost) => void;
  /** Write a post for this time. */
  onAdd: (at: Date) => void;
  onMove: (p: SocialPost, at: Date) => void;
}) {
  const today = new Date();
  const [month, setMonth] = useState(() => new Date(today.getFullYear(), today.getMonth(), 1));
  const [dragged, setDragged] = useState<SocialPost | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const days = monthGrid(month.getFullYear(), month.getMonth());
  const byDay = new Map<string, SocialPost[]>();
  for (const p of posts) {
    if (!p.scheduled_at || p.status === "draft") continue;
    const key = new Date(p.scheduled_at).toDateString();
    byDay.set(key, [...(byDay.get(key) || []), p]);
  }
  const startOn = (day: Date) => {
    const at = new Date(day);
    at.setHours(10, 0, 0, 0);
    // Today at ten may be over: take the next full hour.
    if (at.getTime() <= Date.now()) at.setHours(new Date().getHours() + 1);
    return at;
  };
  const drop = (day: Date) => {
    const p = dragged;
    setDragged(null);
    setOver(null);
    if (!p) return;
    const at = new Date(p.scheduled_at!);
    if (at.toDateString() === day.toDateString()) return;
    at.setFullYear(day.getFullYear(), day.getMonth(), day.getDate());
    onMove(p, at);
  };
  const shift = (n: number) => setMonth((m) => new Date(m.getFullYear(), m.getMonth() + n, 1));
  const arrow = "rounded-lg p-2 text-[var(--text-secondary)] hover:bg-[var(--hover)]";

  return (
    <>
      <div className="surface overflow-hidden">
        <div className="flex items-center gap-1 px-4 py-3">
          <h2 className="flex-1 text-[15px] font-semibold">
            {month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}
          </h2>
          <button type="button" className={arrow} aria-label="Previous month" onClick={() => shift(-1)}>
            <ChevronLeft size={16} />
          </button>
          <button type="button" className={arrow} aria-label="Next month" onClick={() => shift(1)}>
            <ChevronRight size={16} />
          </button>
        </div>
        <div className="overflow-x-auto">
          <div className="grid min-w-[720px] grid-cols-7 border-t border-[var(--border)]">
            {days.slice(0, 7).map((d) => (
              <div key={d.getDay()} className="px-2 py-2 text-[12px] font-medium text-[var(--muted)]">
                {d.toLocaleDateString(undefined, { weekday: "short" })}
              </div>
            ))}
            {days.map((d) => {
              const inMonth = d.getMonth() === month.getMonth();
              const isToday = d.toDateString() === today.toDateString();
              const past = daysFromToday(d) < 0;
              const items = (byDay.get(d.toDateString()) || []).sort((a, b) => a.scheduled_at!.localeCompare(b.scheduled_at!));
              return (
                <div
                  key={d.toISOString()}
                  onDragOver={(e) => {
                    if (!dragged || past) return;
                    e.preventDefault();
                    setOver(d.toDateString());
                  }}
                  onDragLeave={() => setOver((x) => (x === d.toDateString() ? null : x))}
                  onDrop={(e) => {
                    e.preventDefault();
                    drop(d);
                  }}
                  className={`group min-h-[104px] border-t border-[var(--border)] p-1.5 ${
                    over === d.toDateString() ? "bg-[var(--accent-subtle)]" : ""
                  }`}
                >
                  <div className="mb-1 flex items-center justify-between">
                    <div
                      className={`flex h-6 w-6 items-center justify-center rounded-full text-[12px] tabular-nums ${
                        isToday ? "bg-[var(--accent)] font-semibold text-[var(--on-accent)]" : inMonth ? "text-[var(--text-secondary)]" : "text-[var(--muted)] opacity-50"
                      }`}
                    >
                      {d.getDate()}
                    </div>
                    {past ? null : (
                      <button
                        type="button"
                        aria-label={`Write a post for ${d.toLocaleDateString(undefined, { day: "numeric", month: "long" })}`}
                        onClick={() => onAdd(startOn(d))}
                        className="rounded-md p-1 text-[var(--muted)] opacity-50 hover:bg-[var(--hover)] hover:text-[var(--text)] focus-visible:opacity-100 group-hover:opacity-100"
                      >
                        <Plus size={14} />
                      </button>
                    )}
                  </div>
                  {items.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => onOpen(p)}
                      draggable={p.status === "scheduled" && canChange(p)}
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move";
                        e.dataTransfer.setData("text/plain", String(p.id));
                        setDragged(p);
                      }}
                      onDragEnd={() => {
                        setDragged(null);
                        setOver(null);
                      }}
                      title={p.body}
                      className={`mb-1 block w-full rounded-md px-1.5 py-1 text-left text-[11.5px] leading-tight hover:brightness-110 ${
                        isDue(p)
                          ? "bg-[var(--warning-bg)] text-[var(--warning)]"
                          : p.status === "done"
                            ? "bg-[var(--success-bg)] text-[var(--success)]"
                            : "bg-[var(--accent-subtle)] text-[var(--accent-text)]"
                      }`}
                    >
                      <span className="flex items-center gap-1">
                        <span className="tabular-nums">
                          {new Date(p.scheduled_at!).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
                        </span>
                        {p.deliveries.slice(0, 4).map((x) => (
                          <PlatformIcon key={x.id} platform={hub.accounts.find((a) => a.id === x.account_id)?.platform || ""} size={12} />
                        ))}
                      </span>
                      <span className="block truncate">{p.body || p.title || "Media post"}</span>
                    </button>
                  ))}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      <p className="mt-3 text-[13px] text-[var(--muted)]">Press + on a day to write a post for it. Drag a post to another day to move it.</p>
      <Upcoming hub={hub} posts={posts} onOpen={onOpen} />
    </>
  );
}
