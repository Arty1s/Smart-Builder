"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Mail } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { deleteContactMessage, listContactMessages, setContactStatus, type ContactMessage } from "@/lib/contactMessages";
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
};

export default function ContactMessagesPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState("new");
  const [messages, setMessages] = useState<ContactMessage[] | null>(null);
  const [newCount, setNewCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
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
      <PageHeader eyebrow="Internal" title="Messages" description="Sent through the contact form on the website. Email addresses aren't verified." icon={<Mail size={20} />} />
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
            <div className="flex flex-wrap gap-2">
              <a
                href={`mailto:${encodeURIComponent(m.email)}?subject=${encodeURIComponent("Your message to Skept")}`}
                className="inline-flex h-8 items-center rounded-[10px] bg-[var(--accent)] px-3 text-[13px] font-medium text-white hover:bg-[var(--accent-hover)]"
              >
                Reply by email
              </a>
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
