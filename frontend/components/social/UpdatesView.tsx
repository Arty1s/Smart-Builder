"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Input from "@/components/ui/Input";
import Spinner from "@/components/ui/Spinner";
import { content, type Channel, type Drafts, type ShippedUpdate } from "@/lib/content";
import { errorText, when } from "@/lib/social";

const CHANNELS: Array<{ id: Channel; label: string }> = [
  { id: "newsletter", label: "Newsletter draft" },
  { id: "social", label: "Social post draft" },
];

/** Everything that shipped, ready to be turned into patch notes. */
export default function UpdatesView({ onDrafted }: { onDrafted: (made: Drafts) => void }) {
  const [updates, setUpdates] = useState<ShippedUpdate[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [title, setTitle] = useState(() => `What's new in Skept, ${new Date().toLocaleDateString("en-GB", { day: "numeric", month: "long" })}`);
  const [channels, setChannels] = useState<Channel[]>(["newsletter", "social"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sync = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      await content.syncUpdates();
    } catch (e) {
      setError(errorText(e));
    }
    try {
      setUpdates(await content.updates());
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  }, []);

  useEffect(() => {
    void sync();
  }, [sync]);

  const toggle = (n: number) =>
    setPicked((s) => {
      const next = new Set(s);
      if (!next.delete(n)) next.add(n);
      return next;
    });

  const draft = async () => {
    setBusy(true);
    setError(null);
    try {
      onDrafted(await content.draftUpdates(Array.from(picked), title.trim(), channels));
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      {error ? <ErrorBanner message={error} /> : null}
      <div className="flex flex-wrap items-center gap-3">
        <p className="flex-1 text-[13.5px] text-[var(--text-secondary)]">
          Changes that went live, straight from GitHub. Pick the ones people should hear about.
        </p>
        <Button size="sm" variant="secondary" disabled={busy} onClick={sync}>
          <RefreshCw size={14} className={busy ? "animate-spin" : ""} /> Sync
        </Button>
      </div>
      {!updates ? busy ? <Spinner /> : null : null}
      {updates && !updates.length ? (
        <div className="surface">
          <EmptyState title="Nothing has shipped yet" />
        </div>
      ) : null}
      {updates?.length ? (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
          <ul className="surface divide-y divide-[var(--border)]">
            {updates.map((u) => (
              <li key={u.number} className="flex gap-3 p-4 sm:px-5">
                <input id={`update-${u.number}`} type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-[var(--accent)]" checked={picked.has(u.number)} onChange={() => toggle(u.number)} />
                <div className="min-w-0 flex-1">
                  <label htmlFor={`update-${u.number}`} className="cursor-pointer text-[14.5px] font-medium">
                    {u.title}
                  </label>
                  <p className="mt-0.5 text-[12.5px] text-[var(--muted)]">
                    Live since {when(u.shipped_at)}
                    {u.used ? ", already used" : ""}
                  </p>
                  {u.details ? (
                    <details className="mt-1 text-[13px] text-[var(--text-secondary)]">
                      <summary className="cursor-pointer text-[var(--accent-text)]">Details</summary>
                      <p className="mt-1.5 whitespace-pre-line break-words">{u.details}</p>
                    </details>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
          <aside className="surface h-fit space-y-4 p-5 lg:sticky lg:top-0">
            <label className="block text-[13px] text-[var(--text-secondary)]">
              Title
              <Input className="mt-1.5" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <fieldset className="space-y-2 text-[13.5px]">
              <legend className="mb-2 text-[13px] text-[var(--text-secondary)]">Makes a blog draft, and also a</legend>
              {CHANNELS.map((c) => (
                <label key={c.id} className="flex cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-[var(--accent)]"
                    checked={channels.includes(c.id)}
                    onChange={() => setChannels((l) => (l.includes(c.id) ? l.filter((x) => x !== c.id) : [...l, c.id]))}
                  />
                  {c.label}
                </label>
              ))}
            </fieldset>
            <Button className="w-full" disabled={busy || !picked.size || !title.trim()} onClick={draft}>
              {picked.size ? `Make drafts from ${picked.size}` : "Pick some updates"}
            </Button>
            <p className="text-[12.5px] leading-relaxed text-[var(--muted)]">Nothing is published. You edit the drafts first.</p>
          </aside>
        </div>
      ) : null}
    </div>
  );
}
