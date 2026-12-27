"use client";

import React, { useState } from "react";
import { CheckCircle2, Clock, ExternalLink, Eye, HelpCircle, Loader2, Pencil, Trash2, XCircle, Hand } from "lucide-react";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import { Thumb } from "@/components/social/Composer";
import PlatformIcon from "@/components/social/PlatformIcon";
import { needsYou, social, when, type DeliveryStatus, type SocialDelivery, type SocialHubData, type SocialPost } from "@/lib/social";

const STATUS: Record<DeliveryStatus, { label: string; icon: typeof Clock; color: string }> = {
  pending: { label: "Waiting for its time", icon: Clock, color: "text-[var(--muted)]" },
  running: { label: "Going out now", icon: Loader2, color: "text-[var(--accent-text)]" },
  waiting: { label: "Ready for you", icon: Hand, color: "text-[var(--warning)]" },
  published: { label: "Posted", icon: CheckCircle2, color: "text-[var(--success)]" },
  unconfirmed: { label: "Not confirmed", icon: HelpCircle, color: "text-[var(--warning)]" },
  failed: { label: "Not posted", icon: XCircle, color: "text-[var(--danger)]" },
};

type Filter = "attention" | "scheduled" | "draft" | "done";
const FILTERS: Array<{ id: Filter; label: string; empty: string; match: (p: SocialPost) => boolean }> = [
  { id: "attention", label: "Needs you", empty: "Nothing needs you right now.", match: needsYou },
  { id: "scheduled", label: "Scheduled", empty: "Nothing is scheduled.", match: (p) => p.status === "scheduled" },
  { id: "draft", label: "Drafts", empty: "No drafts.", match: (p) => p.status === "draft" },
  { id: "done", label: "Posted", empty: "Nothing has gone out yet.", match: (p) => p.deliveries.some((d) => d.status === "published") },
];

export default function PostList({
  hub,
  posts,
  focus,
  onEdit,
  onCompose,
  onFinish,
  onWatch,
  act,
}: {
  hub: SocialHubData;
  posts: SocialPost[];
  /** Show only this post (opened from the calendar). */
  focus: number | null;
  onEdit: (p: SocialPost) => void;
  onCompose: () => void;
  onFinish: (d: SocialDelivery) => void;
  onWatch: () => void;
  act: (fn: () => Promise<unknown>) => Promise<void>;
}) {
  const [picked, setPicked] = useState<Filter | null>(null);
  const [deleting, setDeleting] = useState<SocialPost | null>(null);
  const [retrying, setRetrying] = useState<SocialDelivery | null>(null);
  const [shot, setShot] = useState<number | null>(null);

  const filter =
    picked ?? (posts.some(needsYou) ? "attention" : posts.some((p) => p.status === "scheduled") ? "scheduled" : posts.some((p) => p.status === "draft") ? "draft" : "done");
  const current = FILTERS.find((f) => f.id === filter)!;
  const list = focus ? posts.filter((p) => p.id === focus) : posts.filter(current.match);
  if (filter === "scheduled") list.sort((a, b) => (a.scheduled_at || "").localeCompare(b.scheduled_at || ""));

  const account = (id: number) => hub.accounts.find((a) => a.id === id);

  return (
    <div className="space-y-4">
      {focus ? null : (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter posts">
          {FILTERS.map((f) => {
            const n = posts.filter(f.match).length;
            return (
              <button
                key={f.id}
                type="button"
                aria-pressed={filter === f.id}
                onClick={() => setPicked(f.id)}
                className={`rounded-full border px-3.5 py-1.5 text-[13px] font-medium ${
                  filter === f.id
                    ? "border-[var(--accent)] bg-[var(--accent-subtle)] text-[var(--text)]"
                    : "border-[var(--border)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]"
                }`}
              >
                {f.label} <span className="ml-1 tabular-nums text-[var(--muted)]">{n}</span>
              </button>
            );
          })}
        </div>
      )}

      {!list.length ? (
        <div className="surface">
          <EmptyState title={current.empty} action={<Button onClick={onCompose}>Write a post</Button>} />
        </div>
      ) : null}

      {list.map((p) => {
        const untouched = p.deliveries.every((d) => d.status === "pending");
        const editable = (p.status === "draft" || p.status === "scheduled") && untouched;
        return (
          <article key={p.id} className="surface p-5">
            <div className="flex gap-4">
              {p.media[0] ? (
                <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-lg bg-[var(--panel-2)]">
                  <Thumb item={p.media[0]} />
                  {p.media.length > 1 ? (
                    <span className="absolute bottom-1 right-1 rounded bg-black/70 px-1.5 text-[11px] text-white">+{p.media.length - 1}</span>
                  ) : null}
                </div>
              ) : null}
              <div className="min-w-0 flex-1">
                <p className="line-clamp-3 whitespace-pre-line break-words text-[15px] leading-relaxed">{p.body || p.title || "No text"}</p>
                <p className="mt-1.5 text-[12.5px] text-[var(--muted)]">
                  {p.status === "draft" ? `Draft from ${when(p.created_at)}` : when(p.scheduled_at)}
                </p>
              </div>
              <div className="flex shrink-0 items-start gap-1">
                {editable ? (
                  <Button variant="ghost" size="sm" onClick={() => onEdit(p)}>
                    <Pencil size={14} /> Edit
                  </Button>
                ) : null}
                {p.status === "scheduled" ? (
                  <Button variant="ghost" size="sm" onClick={() => act(() => social.cancelPost(p.id))}>
                    {untouched ? "Unschedule" : "Stop"}
                  </Button>
                ) : null}
                <Button variant="ghost" size="sm" aria-label="Delete post" onClick={() => setDeleting(p)}>
                  <Trash2 size={14} />
                </Button>
              </div>
            </div>

            {p.deliveries.length ? (
              <ul className="mt-4 divide-y divide-[var(--border)] border-t border-[var(--border)]">
                {p.deliveries.map((d) => {
                  const a = account(d.account_id);
                  const s = STATUS[d.status];
                  const stuck = d.status === "failed" || d.status === "unconfirmed" || d.status === "waiting";
                  return (
                    <li key={d.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 last:pb-0">
                      <PlatformIcon platform={a?.platform || ""} size={22} />
                      <span className="text-[13.5px] font-medium">{a?.name}</span>
                      {p.status !== "draft" ? (
                        <span className={`inline-flex items-center gap-1.5 text-[13px] ${s.color}`}>
                          <s.icon size={14} className={d.status === "running" ? "animate-spin" : ""} /> {s.label}
                        </span>
                      ) : null}
                      <div className="ml-auto flex flex-wrap items-center gap-1">
                        {d.external_url ? (
                          <a
                            href={d.external_url}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="inline-flex items-center gap-1 px-2 text-[13px] text-[var(--accent-text)] hover:underline"
                          >
                            View <ExternalLink size={12} />
                          </a>
                        ) : null}
                        {d.status === "running" ? (
                          <Button size="sm" variant="ghost" onClick={onWatch}>
                            <Eye size={14} /> Watch
                          </Button>
                        ) : null}
                        {stuck && d.attempts && d.status !== "waiting" ? (
                          <Button size="sm" variant="ghost" onClick={() => setShot(d.id)}>
                            What it saw
                          </Button>
                        ) : null}
                        {stuck ? (
                          <>
                            <Button size="sm" variant="ghost" onClick={() => act(() => social.resolve(d.id, "published"))}>
                              It’s posted
                            </Button>
                            {d.status !== "waiting" ? (
                              <Button
                                size="sm"
                                variant="secondary"
                                onClick={() => (d.status === "unconfirmed" ? setRetrying(d) : act(() => social.retry(d.id)))}
                              >
                                Retry
                              </Button>
                            ) : null}
                            <Button size="sm" onClick={() => onFinish(d)}>
                              {d.status === "waiting" ? "Check and post" : "Finish by hand"}
                            </Button>
                          </>
                        ) : null}
                      </div>
                      {d.detail && d.status !== "waiting" ? (
                        <p className="w-full pl-[34px] text-[13px] text-[var(--text-secondary)]">{d.detail}</p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </article>
        );
      })}

      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete this post?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const p = deleting!;
                setDeleting(null);
                void act(() => social.deletePost(p.id));
              }}
            >
              Delete
            </Button>
          </>
        }
      >
        It is removed from the hub only. Anything already posted stays up on the platforms.
      </Dialog>
      <Dialog
        open={!!retrying}
        onClose={() => setRetrying(null)}
        title="Did you check the account?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRetrying(null)}>
              Cancel
            </Button>
            <Button
              onClick={() => {
                const d = retrying!;
                setRetrying(null);
                void act(() => social.retry(d.id));
              }}
            >
              It’s not there, post again
            </Button>
          </>
        }
      >
        The hub already pressed Post once. If the post is up, retrying puts it up twice.
      </Dialog>
      {shot ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="What the browser saw"
          className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-3 bg-black/80 p-4"
          onClick={() => setShot(null)}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={social.screenshotUrl(shot)} alt="The page when it stopped" className="max-h-[85vh] max-w-full rounded-lg" />
          <Button variant="secondary" autoFocus onClick={() => setShot(null)}>
            Close
          </Button>
        </div>
      ) : null}
    </div>
  );
}
