"use client";

import React, { useState } from "react";
import { CheckCircle2, Copy, Download, ExternalLink, MinusCircle, Pencil, Trash2, Wand2 } from "lucide-react";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import { Thumb } from "@/components/social/Composer";
import PlatformIcon from "@/components/social/PlatformIcon";
import { isDue, postingUrl, social, when, type SocialAccount, type SocialDelivery, type SocialHubData, type SocialPost } from "@/lib/social";

type Filter = "due" | "scheduled" | "draft" | "done";
const FILTERS: Array<{ id: Filter; label: string; empty: string; match: (p: SocialPost) => boolean }> = [
  { id: "due", label: "Due now", empty: "Nothing to post right now.", match: isDue },
  { id: "scheduled", label: "Upcoming", empty: "Nothing is scheduled.", match: (p) => p.status === "scheduled" && !isDue(p) },
  { id: "draft", label: "Drafts", empty: "No drafts.", match: (p) => p.status === "draft" },
  { id: "done", label: "Posted", empty: "Nothing has been posted yet.", match: (p) => p.deliveries.some((d) => d.status === "published") },
];

export default function PostList({
  hub,
  posts,
  focus,
  onEdit,
  onCompose,
  onFinish,
  act,
}: {
  hub: SocialHubData;
  posts: SocialPost[];
  /** Show only this post (opened from the calendar). */
  focus: number | null;
  onEdit: (p: SocialPost) => void;
  onCompose: () => void;
  onFinish: (d: SocialDelivery) => void;
  act: (fn: () => Promise<unknown>) => Promise<void>;
}) {
  const [picked, setPicked] = useState<Filter | null>(null);
  const [deleting, setDeleting] = useState<SocialPost | null>(null);

  const filter = picked ?? FILTERS.find((f) => posts.some(f.match))?.id ?? "due";
  const current = FILTERS.find((f) => f.id === filter)!;
  const list = focus ? posts.filter((p) => p.id === focus) : posts.filter(current.match);
  if (filter === "scheduled" || filter === "due") list.sort((a, b) => (a.scheduled_at || "").localeCompare(b.scheduled_at || ""));

  return (
    <div className="space-y-4">
      {focus ? null : (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter posts">
          {FILTERS.map((f) => (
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
              {f.label} <span className="ml-1 tabular-nums text-[var(--muted)]">{posts.filter(f.match).length}</span>
            </button>
          ))}
        </div>
      )}

      {!list.length ? (
        <div className="surface">
          <EmptyState title={current.empty} action={<Button onClick={onCompose}>Write a post</Button>} />
        </div>
      ) : null}

      {list.map((p) => {
        const due = isDue(p);
        const untouched = p.deliveries.every((d) => d.status === "pending");
        return (
          <article key={p.id} className="surface p-5">
            <div className="flex flex-wrap gap-4 sm:flex-nowrap">
              {p.media[0] ? (
                <div className="relative h-20 w-20 shrink-0 overflow-hidden rounded-lg bg-[var(--panel-2)]">
                  <Thumb item={p.media[0]} />
                  {p.media.length > 1 ? (
                    <span className="absolute bottom-1 right-1 rounded bg-black/70 px-1.5 text-[11px] text-white">+{p.media.length - 1}</span>
                  ) : null}
                </div>
              ) : null}
              <div className="min-w-0 flex-1">
                <p className={`whitespace-pre-line break-words text-[15px] leading-relaxed ${due ? "" : "line-clamp-3"}`}>{p.body || p.title || "No text"}</p>
                <p className={`mt-1.5 text-[12.5px] ${due ? "font-medium text-[var(--warning)]" : "text-[var(--muted)]"}`}>
                  {p.status === "draft" ? `Draft from ${when(p.created_at)}` : due ? `Due since ${when(p.scheduled_at)}` : when(p.scheduled_at)}
                </p>
              </div>
              <div className="flex shrink-0 items-start gap-1">
                {untouched ? (
                  <Button variant="ghost" size="sm" onClick={() => onEdit(p)}>
                    <Pencil size={14} /> Edit
                  </Button>
                ) : null}
                {p.status === "scheduled" && untouched ? (
                  <Button variant="ghost" size="sm" onClick={() => act(() => social.unschedulePost(p.id))}>
                    Unschedule
                  </Button>
                ) : null}
                <Button variant="ghost" size="sm" aria-label="Delete post" onClick={() => setDeleting(p)}>
                  <Trash2 size={14} />
                </Button>
              </div>
            </div>

            {due ? <Materials post={p} hub={hub} /> : null}

            {p.deliveries.length ? (
              <ul className="mt-4 divide-y divide-[var(--border)] border-t border-[var(--border)]">
                {p.deliveries.map((d) => {
                  const a = hub.accounts.find((x) => x.id === d.account_id);
                  return a ? <Row key={d.id} post={p} delivery={d} account={a} hub={hub} act={act} onFinish={onFinish} /> : null;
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
    </div>
  );
}

/** What a person needs besides the text: the files, and the title and link for a pin. */
function Materials({ post, hub }: { post: SocialPost; hub: SocialHubData }) {
  const pin = post.deliveries.some((d) => {
    const key = hub.accounts.find((a) => a.id === d.account_id)?.platform;
    return d.status === "pending" && hub.platforms.find((p) => p.key === key)?.needs_title;
  });
  if (!post.media.length && !pin) return null;
  const item = "inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-3 py-1.5 text-[13px] hover:border-[var(--border-strong)]";
  return (
    <div className="mt-4 flex flex-wrap gap-2">
      {post.media.map((m, i) => (
        <a key={m.id} href={social.downloadUrl(m.id)} download className={item}>
          <Download size={14} /> Download {m.kind}
          {post.media.length > 1 ? ` ${i + 1}` : ""}
        </a>
      ))}
      {pin && post.title ? <CopyButton className={item} text={post.title} label="Copy pin title" /> : null}
      {pin && post.link ? <CopyButton className={item} text={post.link} label="Copy pin link" /> : null}
    </div>
  );
}

function CopyButton({ text, label, className }: { text: string; label: string; className: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className={className}
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setDone(true);
      }}
    >
      <Copy size={14} /> {done ? "Copied" : label}
    </button>
  );
}

function Row({
  post,
  delivery: d,
  account: a,
  hub,
  act,
  onFinish,
}: {
  post: SocialPost;
  delivery: SocialDelivery;
  account: SocialAccount;
  hub: SocialHubData;
  act: (fn: () => Promise<unknown>) => Promise<void>;
  onFinish: (d: SocialDelivery) => void;
}) {
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const text = d.body_override ?? post.body;
  const open = d.status === "pending";

  const copyAndOpen = async () => {
    // Opened first: browsers only allow a new tab straight from the click.
    window.open(postingUrl(a, text), "_blank", "noopener,noreferrer");
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  };

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3 last:pb-0">
      <PlatformIcon platform={a.platform} size={22} />
      <span className="text-[13.5px] font-medium">{a.name}</span>
      {d.status === "published" ? (
        <span className="inline-flex items-center gap-1.5 text-[13px] text-[var(--success)]">
          <CheckCircle2 size={14} /> Posted {when(d.finished_at)}
        </span>
      ) : null}
      {d.status === "skipped" ? (
        <span className="inline-flex items-center gap-1.5 text-[13px] text-[var(--muted)]">
          <MinusCircle size={14} /> Skipped
        </span>
      ) : null}
      <div className="ml-auto flex flex-wrap items-center gap-1">
        {open && isDue(post) ? (
          <>
            <Button size="sm" variant="ghost" onClick={() => act(() => social.resolve(d.id, "skipped"))}>
              Skip
            </Button>
            {a.status === "connected" && hub.browser.online ? (
              <Button size="sm" variant="ghost" onClick={() => onFinish(d)}>
                <Wand2 size={14} /> Fill it in for me
              </Button>
            ) : null}
            <Button size="sm" variant={copied ? "secondary" : "primary"} onClick={copyAndOpen}>
              <ExternalLink size={14} /> Copy text and open
            </Button>
            <Button size="sm" variant={copied ? "primary" : "secondary"} onClick={() => act(() => social.resolve(d.id, "published"))}>
              I posted it
            </Button>
          </>
        ) : null}
        {!open ? (
          <Button size="sm" variant="ghost" onClick={() => act(() => social.resolve(d.id, "pending"))}>
            Undo
          </Button>
        ) : null}
      </div>
      {copied && open ? (
        <p role="status" className="w-full pl-[34px] text-[13px] text-[var(--text-secondary)]">
          {copied === "yes" ? "The text is copied. Paste it there, post it, then press “I posted it”." : "Your browser blocked copying. Select the text above and copy it."}
        </p>
      ) : null}
      {d.body_override !== null && open ? (
        <p className="w-full whitespace-pre-line break-words pl-[34px] text-[13px] text-[var(--text-secondary)]">{d.body_override}</p>
      ) : null}
    </li>
  );
}
