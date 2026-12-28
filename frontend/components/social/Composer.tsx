"use client";

import React, { useMemo, useRef, useState } from "react";
import { AlertTriangle, CalendarClock, ImagePlus, Loader2, Send, X } from "lucide-react";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Input from "@/components/ui/Input";
import PlatformIcon from "@/components/social/PlatformIcon";
import {
  addDays,
  contentProblems,
  daysFromToday,
  errorText,
  inDays,
  social,
  toLocalInput,
  type SocialHubData,
  type SocialMedia,
  type SocialPost,
  type SocialPostInput,
} from "@/lib/social";

export type ComposerStart = { at?: Date; targets?: number[] };

export default function Composer({
  hub,
  post,
  onSaved,
  onOpenAccounts,
  start,
}: {
  hub: SocialHubData;
  post: SocialPost | null;
  onSaved: (saved: SocialPost, action: SocialPostInput["action"]) => void;
  onOpenAccounts: () => void;
  /** Where a new post starts: the day picked in the calendar, or what the last post used. */
  start?: ComposerStart;
}) {
  const [body, setBody] = useState(post?.body ?? "");
  const [title, setTitle] = useState(post?.title ?? "");
  const [link, setLink] = useState(post?.link ?? "");
  const [media, setMedia] = useState<SocialMedia[]>(post?.media ?? []);
  const [targets, setTargets] = useState<number[]>(
    post ? post.deliveries.map((d) => d.account_id) : start?.targets ?? hub.accounts.map((a) => a.id)
  );
  const [overrides, setOverrides] = useState<Record<number, string>>(() =>
    Object.fromEntries((post?.deliveries ?? []).filter((d) => d.body_override !== null).map((d) => [d.account_id, d.body_override!]))
  );
  const [tab, setTab] = useState<number | "all">("all");
  const [at, setAt] = useState(() => {
    const saved = post?.scheduled_at ? new Date(post.scheduled_at) : start?.at;
    if (saved && saved.getTime() > Date.now()) return toLocalInput(saved);
    const next = new Date(Date.now() + 3600_000);
    next.setMinutes(0, 0, 0);
    return toLocalInput(next);
  });
  const [uploading, setUploading] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const platform = (key: string) => hub.platforms.find((p) => p.key === key);
  const selected = hub.accounts.filter((a) => targets.includes(a.id));
  const active = tab !== "all" && targets.includes(tab) ? tab : "all";
  const textFor = (id: number) => overrides[id] ?? body;
  const needsPinFields = selected.some((a) => platform(a.platform)?.needs_title);

  const problems = useMemo(
    () =>
      selected.flatMap((a) => {
        const p = hub.platforms.find((x) => x.key === a.platform);
        if (!p) return [];
        const list = contentProblems(p, overrides[a.id] ?? body, title, media);
        return list.map((text) => ({ id: a.id, name: a.name, text }));
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [hub, targets, overrides, body, title, media]
  );
  const started = Boolean(body.trim() || media.length || Object.keys(overrides).length);
  const ready = selected.length > 0 && problems.length === 0 && !uploading && !busy;

  const toggle = (id: number) => setTargets((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id]));

  const addFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    setError(null);
    for (const f of Array.from(files).slice(0, 10 - media.length)) {
      setUploading((n) => n + 1);
      try {
        const item = await social.upload(f);
        setMedia((m) => [...m, item]);
      } catch (e) {
        setError(`${f.name}: ${errorText(e)}`);
      } finally {
        setUploading((n) => n - 1);
      }
    }
  };

  const time = new Date(at);

  const submit = async (action: SocialPostInput["action"]) => {
    setBusy(true);
    setError(null);
    try {
      const saved = await social.savePost(post?.id ?? null, {
        title: title.trim() || null,
        body,
        link: link.trim() || null,
        media: media.map((m) => m.id),
        targets: targets.map((id) => ({ account_id: id, body: overrides[id] ?? null })),
        action,
        scheduled_at: action === "schedule" && !Number.isNaN(time.getTime()) ? time.toISOString() : null,
      });
      onSaved(saved, action);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  if (!hub.accounts.length) {
    return (
      <div className="surface">
        <EmptyState
          title="Add your first account"
          description="Add a company account, then plan its posts here."
          action={<Button onClick={onOpenAccounts}>Add an account</Button>}
        />
      </div>
    );
  }

  const shown = active === "all" ? body : textFor(active);
  const activeAccount = hub.accounts.find((a) => a.id === active);
  const limits = (activeAccount ? [activeAccount] : selected)
    .filter((a) => active !== "all" || overrides[a.id] === undefined)
    .map((a) => platform(a.platform))
    .filter((p): p is NonNullable<typeof p> => Boolean(p));
  const tightest = limits.sort((a, b) => a.max_chars - b.max_chars)[0];
  const left = tightest ? tightest.max_chars - Array.from(shown).length : null;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-5">
        {error ? <ErrorBanner message={error} /> : null}

        <fieldset>
          <legend className="mb-2 text-[13px] font-medium text-[var(--text-secondary)]">Post to</legend>
          <div className="flex flex-wrap gap-2">
            {hub.accounts.map((a) => {
              const on = targets.includes(a.id);
              return (
                <button
                  key={a.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(a.id)}
                  className={`flex items-center gap-2 rounded-full border py-1.5 pl-1.5 pr-3.5 text-[13px] font-medium ${
                    on
                      ? "border-[var(--accent)] bg-[var(--accent-subtle)] text-[var(--text)]"
                      : "border-[var(--border)] text-[var(--muted)] hover:border-[var(--border-strong)]"
                  }`}
                >
                  <span className={on ? "flex" : "flex opacity-50 grayscale"}>
                    <PlatformIcon platform={a.platform} size={22} />
                  </span>
                  {a.name}
                </button>
              );
            })}
          </div>
        </fieldset>

        <div
          className={`surface overflow-hidden ${dragging ? "ring-2 ring-[var(--accent)]" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            void addFiles(e.dataTransfer.files);
          }}
        >
          {selected.length > 1 ? (
            <div role="tablist" aria-label="Text for" className="flex gap-1 overflow-x-auto border-b border-[var(--border)] px-2 pt-2">
              {[{ id: "all" as const, name: "Everywhere", platform: "" }, ...selected].map((a) => (
                <button
                  key={a.id}
                  role="tab"
                  aria-selected={active === a.id}
                  onClick={() => setTab(a.id)}
                  className={`-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2 text-[13px] font-medium ${
                    active === a.id ? "border-[var(--accent)] text-[var(--text)]" : "border-transparent text-[var(--muted)] hover:text-[var(--text)]"
                  }`}
                >
                  {a.platform ? <PlatformIcon platform={a.platform} size={16} /> : null}
                  {a.name}
                  {a.id !== "all" && overrides[a.id] !== undefined ? (
                    <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" aria-label="has its own text" />
                  ) : null}
                </button>
              ))}
            </div>
          ) : null}
          <textarea
            value={shown}
            onChange={(e) =>
              active === "all" ? setBody(e.target.value) : setOverrides((o) => ({ ...o, [active]: e.target.value }))
            }
            rows={9}
            autoFocus={!!start}
            aria-label={activeAccount ? `Text for ${activeAccount.name}` : "Post text"}
            placeholder="What do you want to say?"
            className="block w-full resize-y bg-transparent px-5 py-4 text-[16px] leading-relaxed placeholder:text-[var(--muted)] focus:outline-none"
          />
          {activeAccount && overrides[activeAccount.id] !== undefined ? (
            <div className="px-5 pb-2 text-[12.5px] text-[var(--muted)]">
              {activeAccount.name} has its own text.{" "}
              <button
                type="button"
                className="text-[var(--accent-text)] hover:underline"
                onClick={() => setOverrides(({ [activeAccount.id]: _, ...rest }) => rest)}
              >
                Use the shared text
              </button>
            </div>
          ) : null}

          {media.length || uploading ? (
            <div className="flex flex-wrap gap-2 px-5 pb-4">
              {media.map((m) => (
                <div key={m.id} className="relative h-24 w-24 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--panel-2)]">
                  <Thumb item={m} />
                  <button
                    type="button"
                    aria-label={`Remove ${m.name || m.kind}`}
                    onClick={() => setMedia((list) => list.filter((x) => x.id !== m.id))}
                    className="absolute right-1 top-1 rounded-full bg-black/70 p-1 text-white hover:bg-black"
                  >
                    <X size={12} />
                  </button>
                </div>
              ))}
              {uploading ? (
                <div className="flex h-24 w-24 items-center justify-center rounded-lg border border-dashed border-[var(--border-strong)]">
                  <Loader2 size={18} className="animate-spin text-[var(--muted)]" aria-label="Uploading" />
                </div>
              ) : null}
            </div>
          ) : null}

          <div className="flex items-center justify-between border-t border-[var(--border)] px-3 py-2">
            <Button variant="ghost" size="sm" onClick={() => file.current?.click()} disabled={media.length >= 10}>
              <ImagePlus size={16} /> Add images or a video
            </Button>
            <input
              ref={file}
              type="file"
              multiple
              hidden
              accept="image/jpeg,image/png,image/gif,image/webp,video/mp4,video/quicktime"
              onChange={(e) => {
                void addFiles(e.target.files);
                e.target.value = "";
              }}
            />
            {left !== null ? (
              <span className={`pr-2 text-[12.5px] tabular-nums ${left < 0 ? "font-semibold text-[var(--danger)]" : "text-[var(--muted)]"}`}>
                {left.toLocaleString()} left on {tightest!.label}
              </span>
            ) : null}
          </div>
        </div>

        {needsPinFields ? (
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-[13px] text-[var(--text-secondary)]">
              Pin title
              <Input className="mt-1.5" maxLength={100} value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label className="block text-[13px] text-[var(--text-secondary)]">
              Pin link (optional)
              <Input className="mt-1.5" type="url" placeholder="https://" value={link} onChange={(e) => setLink(e.target.value)} />
            </label>
          </div>
        ) : null}
      </div>

      <aside className="surface h-fit space-y-4 p-5 lg:sticky lg:top-0">
        <label className="block text-[13px] text-[var(--text-secondary)]">
          <span className="mb-1.5 flex items-center gap-1.5">
            <CalendarClock size={14} /> Schedule for
          </span>
          <Input type="datetime-local" value={at} min={toLocalInput(new Date())} onChange={(e) => setAt(e.target.value)} />
          <span className="mt-1 block text-[12px] text-[var(--muted)]">
            {Number.isNaN(time.getTime()) ? null : `${inDays(daysFromToday(time))}. `}Your time ({Intl.DateTimeFormat().resolvedOptions().timeZone})
          </span>
        </label>
        <label className="flex items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          In
          <Input
            type="number"
            min={0}
            max={3650}
            aria-label="Days from today"
            className="!w-[76px]"
            value={Number.isNaN(time.getTime()) ? "" : daysFromToday(time)}
            onChange={(e) => {
              const days = parseInt(e.target.value, 10);
              if (Number.isNaN(days) || days < 0 || days > 3650) return;
              const base = Number.isNaN(time.getTime()) ? new Date() : time;
              setAt(toLocalInput(addDays(base, days - daysFromToday(base))));
            }}
            onFocus={(e) => e.target.select()}
          />
          days
        </label>
        <Button className="w-full" disabled={!ready || !at} onClick={() => submit("schedule")}>
          Schedule
        </Button>
        <Button variant="secondary" className="w-full" disabled={!ready} onClick={() => submit("now")}>
          <Send size={14} /> Get it ready now
        </Button>
        <p className="text-[12.5px] leading-relaxed text-[var(--muted)]">Nothing goes out by itself. When it’s time, the hub reminds you and you post it.</p>
        <Button variant="ghost" className="w-full" disabled={busy || uploading > 0 || !started} onClick={() => submit("draft")}>
          Save as draft
        </Button>

        {started && problems.length ? (
          <ul className="space-y-1.5 border-t border-[var(--border)] pt-4 text-[13px]" aria-label="To fix before posting">
            {problems.map((p) => (
              <li key={`${p.id}-${p.text}`} className="flex gap-2 text-[var(--text-secondary)]">
                <AlertTriangle size={14} className="mt-0.5 shrink-0 text-[var(--warning)]" />
                <span>
                  <span className="font-medium text-[var(--text)]">{p.name}</span>: {p.text}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {!selected.length ? <p className="text-[13px] text-[var(--muted)]">Pick at least one account.</p> : null}
      </aside>
    </div>
  );
}

export function Thumb({ item }: { item: SocialMedia }) {
  const src = social.mediaUrl(item.id);
  return item.kind === "video" ? (
    <video src={src} muted preload="metadata" className="h-full w-full object-cover" />
  ) : (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={item.name || ""} className="h-full w-full object-cover" />
  );
}
