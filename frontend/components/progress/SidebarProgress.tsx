"use client";

import Link from "next/link";
import { Flame } from "lucide-react";
import Ring from "@/components/progress/Ring";
import { levelShare, nextUp, plural, useProgress } from "@/lib/progress";

/** Level and next step, always in view. Fills up the moment a task finishes. */
export default function SidebarProgress({ userId, collapsed }: { userId: number; collapsed: boolean }) {
  const p = useProgress(userId);
  if (!p) return null;
  const ring = (
    <Ring share={levelShare(p)} size={40} stroke={4} label={`Level ${p.level.number}`}>
      <span className="text-[13px] font-semibold tabular-nums">{p.level.number}</span>
    </Ring>
  );
  return (
    <Link
      href="/dashboard"
      title={collapsed ? `Level ${p.level.number}. ${nextUp(p)}` : undefined}
      className={`tone-violet nav-item mb-1 flex items-center gap-3 rounded-xl ${collapsed ? "justify-center py-1" : "bg-[rgba(148,170,230,0.06)] p-2.5"}`}
    >
      {ring}
      {collapsed ? null : (
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-semibold text-[var(--text)]">{nextUp(p)}</span>
          <span className="mt-0.5 flex items-center gap-1 text-[12px] text-[var(--text-secondary)]">
            {p.streak.current > 1 ? (
              <>
                <Flame size={12} className="text-[#fbbf24]" /> {plural(p.streak.current, "day")} in a row
              </>
            ) : (
              `${plural(p.total, "task")} finished`
            )}
          </span>
        </span>
      )}
    </Link>
  );
}
