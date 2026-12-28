import React from "react";
import { Check } from "lucide-react";
import type { Progress } from "@/lib/progress";
import { plural } from "@/lib/progress";

/** Monday to Sunday. Lit days had at least one finished task; empty days are just empty. */
export default function WeekDots({ progress }: { progress: Progress }) {
  return (
    <ol className="flex justify-between gap-1.5" aria-label="This week">
      {progress.week.map((d) => {
        const name = new Date(`${d.day}T00:00:00`).toLocaleDateString(undefined, { weekday: "long" });
        const today = d.day === progress.today_date;
        return (
          <li key={d.day} className="flex flex-col items-center gap-1.5" aria-label={`${name}: ${plural(d.count, "task")}`}>
            <span
              className={`week-dot flex h-8 w-8 items-center justify-center rounded-full text-[12px] font-semibold ${d.count ? "is-lit" : ""} ${today ? "is-today" : ""}`}
              aria-hidden="true"
            >
              {d.count ? <Check size={15} strokeWidth={3} /> : null}
            </span>
            <span className={`text-[11px] ${today ? "font-semibold text-[var(--text)]" : "text-[var(--muted)]"}`} aria-hidden="true">
              {name.slice(0, 1)}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
