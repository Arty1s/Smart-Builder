"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Plus, Send, Trash2 } from "lucide-react";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Input from "@/components/ui/Input";
import Spinner from "@/components/ui/Spinner";
import MarkdownEditor from "@/components/social/MarkdownEditor";
import { content, type Newsletter, type NewsletterData, type NewsletterInput, type Subscriber } from "@/lib/content";
import { errorText, toLocalInput, when } from "@/lib/social";

const REFRESH_MS = 5000;
const people = (n: number) => `${n.toLocaleString()} ${n === 1 ? "person" : "people"}`;

function status(n: Newsletter): { label: string; variant: "muted" | "accent" | "warning" | "success"; text: string } {
  const due = n.status === "scheduled" && new Date(n.scheduled_at!).getTime() <= Date.now();
  switch (n.status) {
    case "sent":
      return { label: "Sent", variant: "success", text: `Sent to ${people(n.sent_count)}, ${when(n.sent_at)}` };
    case "sending":
      return { label: "Sending", variant: "accent", text: `${people(n.sent_count)} so far` };
    case "stopped":
      return { label: "Not finished", variant: "warning", text: `Reached ${people(n.sent_count)}. Send again to reach the rest; nobody gets it twice.` };
    case "scheduled":
      return due
        ? { label: "Due now", variant: "warning", text: `Planned for ${when(n.scheduled_at)}` }
        : { label: "Planned", variant: "accent", text: `Reminder ${when(n.scheduled_at)}` };
    default:
      return { label: "Draft", variant: "muted", text: `Draft from ${when(n.created_at)}` };
  }
}

export default function NewsletterView({ onNotice }: { onNotice: (text: string) => void }) {
  const [data, setData] = useState<NewsletterData | null>(null);
  const [editing, setEditing] = useState<Newsletter | "new" | null>(null);
  const [sending, setSending] = useState<Newsletter | null>(null);
  const [deleting, setDeleting] = useState<Newsletter | null>(null);
  const [list, setList] = useState<Subscriber[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await content.newsletters());
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const active = data?.newsletters.some((n) => n.status === "sending");
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorText(e));
    }
    await load();
  };

  if (editing) {
    return (
      <Editor
        newsletter={editing === "new" ? null : editing}
        onBack={() => setEditing(null)}
        onSaved={(n) => {
          setEditing(null);
          onNotice(n.status === "scheduled" ? `Planned. The hub reminds you ${when(n.scheduled_at)}, and you send it.` : "Draft saved.");
          void load();
        }}
      />
    );
  }
  if (!data) return error ? <ErrorBanner message={error} /> : <Spinner />;

  const s = data.subscribers;
  return (
    <div className="space-y-4">
      {error ? <ErrorBanner message={error} /> : null}
      {!data.email_ready ? (
        <p className="rounded-lg border border-[var(--warning-line)] bg-[var(--warning-bg)] px-4 py-2.5 text-[13.5px] text-[var(--warning)]">
          Email isn’t set up yet, so newsletters can’t be sent. You can write and plan them, and people can already sign up on the website.
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <p className="flex-1 text-[13.5px] text-[var(--text-secondary)]">
          {people(s.subscribed)} on the list
          {s.pending ? `, ${s.pending.toLocaleString()} still to confirm their address` : ""}.{" "}
          <button
            type="button"
            className="text-[var(--accent-text)] hover:underline"
            onClick={() => (list ? setList(null) : run(async () => setList(await content.subscribers())))}
          >
            {list ? "Hide the list" : "See the list"}
          </button>
        </p>
        {data.email_ready && s.unasked ? (
          <Button
            size="sm"
            variant="secondary"
            onClick={() =>
              run(async () => {
                const { asked } = await content.askSubscribers();
                onNotice(`Asked ${people(asked)} to confirm.`);
              })
            }
          >
            Ask {s.unasked} to confirm
          </Button>
        ) : null}
        <Button onClick={() => setEditing("new")}>
          <Plus size={15} /> Write a newsletter
        </Button>
      </div>

      {list ? (
        <ul className="surface max-h-[320px] divide-y divide-[var(--border)] overflow-y-auto text-[13.5px]">
          {list.length ? null : <li className="p-4 text-[var(--muted)]">Nobody has signed up yet.</li>}
          {list.map((p) => (
            <li key={p.id} className="flex items-center gap-3 px-4 py-2">
              <span className="min-w-0 flex-1 truncate">{p.email}</span>
              <span className="text-[var(--muted)]">
                {p.status === "subscribed" ? "On the list" : p.status === "pending" ? "Not confirmed" : "Unsubscribed"}
              </span>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Erase ${p.email}`}
                title="Erase this address"
                onClick={() =>
                  run(async () => {
                    await content.deleteSubscriber(p.id);
                    setList(await content.subscribers());
                  })
                }
              >
                <Trash2 size={14} />
              </Button>
            </li>
          ))}
        </ul>
      ) : null}

      {data.newsletters.length ? (
        <ul className="surface divide-y divide-[var(--border)]">
          {data.newsletters.map((n) => {
            const st = status(n);
            const editable = n.status === "draft" || n.status === "scheduled";
            return (
              <li key={n.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 p-4 sm:px-5">
                <button type="button" disabled={!editable} onClick={() => setEditing(n)} className="min-w-[200px] flex-1 text-left enabled:hover:text-[var(--accent-text)]">
                  <span className="font-semibold">{n.subject}</span>
                  <span className="mt-0.5 block text-[13px] text-[var(--muted)]">{st.text}</span>
                </button>
                <Badge variant={st.variant}>{st.label}</Badge>
                <div className="flex gap-1">
                  {editable ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={!data.email_ready}
                      onClick={() => run(async () => onNotice(`Sent a copy to ${(await content.testNewsletter(n.id)).sent_to}.`))}
                    >
                      Send me a copy
                    </Button>
                  ) : null}
                  {editable || n.status === "stopped" ? (
                    <Button size="sm" disabled={!data.email_ready || !s.subscribed} onClick={() => setSending(n)}>
                      <Send size={14} /> Send
                    </Button>
                  ) : null}
                  {editable ? (
                    <Button size="sm" variant="ghost" aria-label={`Delete ${n.subject}`} onClick={() => setDeleting(n)}>
                      <Trash2 size={14} />
                    </Button>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <div className="surface">
          <EmptyState title="No newsletters yet" />
        </div>
      )}

      <Dialog
        open={!!sending}
        onClose={() => setSending(null)}
        title="Send this newsletter?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setSending(null)}>
              Cancel
            </Button>
            <Button
              onClick={() => {
                const n = sending!;
                setSending(null);
                void run(() => content.sendNewsletter(n.id));
              }}
            >
              Send it
            </Button>
          </>
        }
      >
        “{sending?.subject}” goes to {people(Math.max(0, s.subscribed - (sending?.sent_count ?? 0)))}. You can’t take it back.
      </Dialog>
      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={`Delete “${deleting?.subject}”?`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const n = deleting!;
                setDeleting(null);
                void run(() => content.deleteNewsletter(n.id));
              }}
            >
              Delete
            </Button>
          </>
        }
      >
        The draft can’t be brought back.
      </Dialog>
    </div>
  );
}

function Editor({ newsletter, onBack, onSaved }: { newsletter: Newsletter | null; onBack: () => void; onSaved: (n: Newsletter) => void }) {
  const [subject, setSubject] = useState(newsletter?.subject ?? "");
  const [preview, setPreview] = useState(newsletter?.preview ?? "");
  const [body, setBody] = useState(newsletter?.body ?? "");
  const [at, setAt] = useState(() => (newsletter?.scheduled_at ? toLocalInput(new Date(newsletter.scheduled_at)) : ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (action: NewsletterInput["action"]) => {
    setBusy(true);
    setError(null);
    try {
      onSaved(
        await content.saveNewsletter(newsletter?.id ?? null, {
          subject,
          preview,
          body,
          action,
          scheduled_at: action === "schedule" ? new Date(at).toISOString() : null,
        })
      );
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  const label = "block text-[13px] text-[var(--text-secondary)]";
  return (
    <div className="space-y-4">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-[13px] text-[var(--accent-text)] hover:underline">
        <ArrowLeft size={14} /> All newsletters
      </button>
      {error ? <ErrorBanner message={error} /> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="space-y-4">
          <label className={label}>
            Subject
            <Input className="mt-1.5" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
          </label>
          <label className={label}>
            Preview text, shown after the subject in the inbox
            <Input className="mt-1.5" maxLength={200} value={preview} onChange={(e) => setPreview(e.target.value)} />
          </label>
          <MarkdownEditor label="Newsletter text" value={body} onChange={setBody} onError={setError} />
        </div>
        <aside className="surface h-fit space-y-4 p-5">
          <Button className="w-full" disabled={busy || !subject.trim()} onClick={() => save("draft")}>
            Save as draft
          </Button>
          <label className={label}>
            Remind us to send it
            <Input className="mt-1.5" type="datetime-local" value={at} min={toLocalInput(new Date())} onChange={(e) => setAt(e.target.value)} />
          </label>
          <Button variant="secondary" className="w-full" disabled={busy || !subject.trim() || !body.trim() || !at} onClick={() => save("schedule")}>
            Plan it
          </Button>
          <p className="text-[12.5px] leading-relaxed text-[var(--muted)]">
            It never goes out by itself. Someone presses Send. An unsubscribe link is added at the bottom of every copy.
          </p>
        </aside>
      </div>
    </div>
  );
}
