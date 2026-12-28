"use client";

import React from "react";
import PlatformIcon from "@/components/social/PlatformIcon";
import { daysFromToday, inDays, isDue, when, type SocialHubData, type SocialPost } from "@/lib/social";

/** Every scheduled post in order, however far away. */
export default function Upcoming({ hub, posts, onOpen }: { hub: SocialHubData; posts: SocialPost[]; onOpen: (p: SocialPost) => void }) {
  const list = posts
    .filter((p) => p.status === "scheduled" && p.scheduled_at && !isDue(p))
    .sort((a, b) => a.scheduled_at!.localeCompare(b.scheduled_at!));
  if (!list.length) return null;
  return (
    <section aria-label="Coming up" className="mt-8">
      <h2 className="mb-3 text-[15px] font-semibold">
        Coming up <span className="font-normal tabular-nums text-[var(--muted)]">{list.length}</span>
      </h2>
      <ol className="surface divide-y divide-[var(--border)]">
        {list.map((p) => (
          <li key={p.id}>
            <button type="button" onClick={() => onOpen(p)} className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-left hover:bg-[var(--hover)] sm:flex-nowrap sm:px-5">
              <span className="w-[86px] shrink-0 text-[13.5px] font-medium">{inDays(daysFromToday(new Date(p.scheduled_at!)))}</span>
              <span className="w-[170px] shrink-0 text-[13px] tabular-nums text-[var(--muted)]">{when(p.scheduled_at)}</span>
              <span className="flex shrink-0 gap-1">
                {p.deliveries.map((d) => (
                  <PlatformIcon key={d.id} platform={hub.accounts.find((a) => a.id === d.account_id)?.platform || ""} size={16} />
                ))}
              </span>
              <span className="w-full min-w-0 truncate text-[13.5px] text-[var(--text-secondary)] sm:w-auto sm:flex-1">{p.body || p.title || "Media post"}</span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
