"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Mail } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { createResetLink, deleteContactMessage, listContactMessages, setContactStatus, type ContactMessage } from "@/lib/contactMessages";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import PageHeader from "@/components/ui/PageHeader";
import Spinner from "@/components/ui/Spinner";
import Tabs from "@/components/ui/Tabs";

const TOPIC: Record<string, string> = {
  question: "Question",
  account: "Account",
  bug: "Bug",
  privacy: "Privacy request",
  business: "Business",
  password_reset: "Password reset",
};

export default function ContactMessagesPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState("new");
  const [messages, setMessages] = useState<ContactMessage[] | null>(null);
  const [newCount, setNewCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [links, setLinks] = useState<Record<number, string>>({});
  const [deleting, setDeleting] = useState<ContactMessage | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await listContactMessages(tab === "all" ? undefined : (tab as ContactMessage["status"]));
      setMessages(res.messages);
      setNewCount(res.new_count);
    } catch (e) {
      setMessages([]);
      setError(e instanceof Error ? e.message : "Couldn't load messages");
    }
  }, [tab]);

  useEffect(() => {
    if (user?.is_admin) load();
  }, [user?.is_admin, load]);

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work");
    }
  };

  if (loading || !user) return null;
  if (!user.is_admin) return <EmptyState title="Admins only" description="You don't have access to this page." />;

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader eyebrow="Internal" title="Messages" description="Contact form messages and password reset requests. Email addresses on contact messages aren't verified." icon={<Mail size={20} />} />
      <Tabs
        tabs={[
          { id: "new", label: newCount ? `New (${newCount})` : "New" },
          { id: "done", label: "Done" },
          { id: "all", label: "All" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {error && <ErrorBanner message={error} />}
      {messages === null ? (
        <Spinner />
      ) : messages.length === 0 && !error ? (
        <EmptyState title={tab === "new" ? "Nothing new" : "No messages"} description="Messages from the contact page show up here." />
      ) : (
        messages.map((m) => (
          <Card key={m.id} className="space-y-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-semibold">{m.name || m.email}</span>
              {m.name && <span className="text-sm text-[var(--text-secondary)]">{m.email}</span>}
              <Badge variant={m.topic === "privacy" ? "warning" : "muted"}>{TOPIC[m.topic] ?? m.topic}</Badge>
              <span className="ml-auto text-[13px] text-[var(--muted)]">{m.created_at ? new Date(m.created_at).toLocaleString() : ""}</span>
            </div>
            <p className="whitespace-pre-wrap break-words text-[15px] leading-relaxed text-[var(--text-secondary)]">{m.message}</p>
            {links[m.id] && (
              <div className="space-y-2 rounded-xl border border-[var(--border)] p-3 text-[13px]" role="status">
                <p className="text-[var(--text-secondary)]">
                  Send this only to {m.email}. Anyone with the link can set a new password. It works once and expires in 24 hours.
                </p>
                <code className="block break-all">{links[m.id]}</code>
                <a
                  className="inline-block font-medium text-[var(--accent-text)] hover:underline"
                  href={`mailto:${encodeURIComponent(m.email)}?subject=${encodeURIComponent("Reset your Skept password")}&body=${encodeURIComponent(`Choose a new password here:\n\n${links[m.id]}\n\nThe link works once and expires in 24 hours. If you didn't ask for this, ignore this email.`)}`}
                >
                  Write the email
                </a>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              {m.topic === "password_reset" && (
                <Button
                  size="sm"
                  onClick={async () => {
                    setError(null);
                    try {
                      const { link } = await createResetLink(m.id);
                      setLinks((prev) => ({ ...prev, [m.id]: link }));
                    } catch (e) {
                      setError(e instanceof Error ? e.message : "Couldn't create the link");
                    }
                  }}
                >
                  {links[m.id] ? "Create another link" : "Create reset link"}
                </Button>
              )}
              {m.topic !== "password_reset" && <a
                href={`mailto:${encodeURIComponent(m.email)}?subject=${encodeURIComponent("Your message to Skept")}`}
                className="inline-flex h-8 items-center rounded-[10px] bg-[var(--accent)] px-3 text-[13px] font-medium text-[var(--on-accent)] hover:bg-[var(--accent-hover)]"
              >
                Reply by email
              </a>}
              <Button size="sm" variant="secondary" onClick={() => act(() => setContactStatus(m.id, m.status === "new" ? "done" : "new"))}>
                {m.status === "new" ? "Mark as done" : "Mark as new"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setDeleting(m)}>
                Delete
              </Button>
            </div>
          </Card>
        ))
      )}
      <Dialog
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title="Delete this message?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>Cancel</Button>
            <Button
              variant="danger"
              onClick={() => {
                const id = deleting!.id;
                setDeleting(null);
                act(() => deleteContactMessage(id));
              }}
            >
              Delete
            </Button>
          </>
        }
      >
        The message from {deleting?.email} will be gone for good.
      </Dialog>
    </div>
  );
}
