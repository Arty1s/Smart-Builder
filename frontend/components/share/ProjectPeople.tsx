"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { shareUrl, type People } from "@/lib/sharing";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Select from "@/components/ui/Select";
import CopyLink from "@/components/share/CopyLink";

const ROLES = [
  { value: "editor", label: "Can edit" },
  { value: "viewer", label: "Can view" },
];
const ROLE_LABEL: Record<string, string> = { owner: "Owner", editor: "Can edit", viewer: "Can view" };

export function Avatar({ name }: { name: string }) {
  return (
    <span
      title={name}
      className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-[var(--border-strong)] bg-[var(--panel-2)] text-[11px] font-semibold uppercase text-[var(--text)]"
    >
      {name.slice(0, 1)}
    </span>
  );
}

function day(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

/** Who can open a project, and inviting more people. */
export default function ProjectPeople({ projectId, onChanged }: { projectId: number; onChanged?: (p: People) => void }) {
  const [people, setPeople] = useState<People | null>(null);
  const [role, setRole] = useState("editor");
  const [email, setEmail] = useState("");
  const [link, setLink] = useState<{ url: string; email: string | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const p = await api.get<People>(`/projects/${projectId}/members`);
    setPeople(p);
    onChanged?.(p);
  }, [projectId, onChanged]);

  useEffect(() => {
    load().catch((e) => setError(e instanceof Error ? e.message : "Couldn't load people"));
  }, [load]);

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const invite = (e: React.FormEvent) => {
    e.preventDefault();
    void act(async () => {
      const made = await api.post<{ path: string; email: string | null }>(`/projects/${projectId}/invites`, {
        role,
        email: email.trim() || null,
      });
      setLink({ url: shareUrl(made.path), email: made.email });
      setEmail("");
    });
  };

  const isOwner = people?.role === "owner";

  return (
    <div className="space-y-5">
      {isOwner ? (
        <form onSubmit={invite} className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <Input
              type="email"
              aria-label="Their email (optional)"
              placeholder="Their email (optional)"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="min-w-[180px] flex-1"
            />
            <Select aria-label="What they can do" options={ROLES} value={role} onChange={(e) => setRole(e.target.value)} />
            <Button type="submit" disabled={busy}>
              Create invite link
            </Button>
          </div>
          <p className="text-[13px] text-[var(--muted)]">
            {role === "editor"
              ? "Editors can chat, add files and change the instructions. What they run counts towards your plan."
              : "Viewers can read the chats and files, but not change anything."}{" "}
            With an email, only that account can use the link.
          </p>
          {link ? (
            <div className="space-y-2 rounded-xl border border-[var(--border)] p-3">
              <CopyLink url={link.url} label="Invite link" />
              <p className="text-[13px] text-[var(--text-secondary)]">
                Send this to {link.email || "one person"} yourself. It works once, for 7 days, and you can&apos;t see it again after you leave.
              </p>
            </div>
          ) : null}
        </form>
      ) : null}

      <ul className="divide-y divide-[var(--border)]">
        {people?.owner ? (
          <li className="flex items-center gap-3 py-2.5">
            <Avatar name={people.owner.name} />
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{people.owner.name}</span>
            <span className="text-[13px] text-[var(--muted)]">Owner</span>
          </li>
        ) : null}
        {(people?.members || []).map((m) => (
          <li key={m.user_id} className="flex items-center gap-3 py-2.5">
            <Avatar name={m.name} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{m.name}</div>
              {m.email ? <div className="truncate text-[12.5px] text-[var(--muted)]">{m.email}</div> : null}
            </div>
            {isOwner ? (
              <>
                <Select
                  aria-label={`What ${m.name} can do`}
                  options={ROLES}
                  value={m.role}
                  disabled={busy}
                  onChange={(e) => act(() => api.patch(`/projects/${projectId}/members/${m.user_id}`, { role: e.target.value }))}
                  className="py-1.5 text-[13px]"
                />
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  aria-label={`Remove ${m.name}`}
                  onClick={() => act(() => api.delete(`/projects/${projectId}/members/${m.user_id}`))}
                >
                  Remove
                </Button>
              </>
            ) : (
              <span className="text-[13px] text-[var(--muted)]">{ROLE_LABEL[m.role]}</span>
            )}
          </li>
        ))}
        {(people?.invites || []).map((i) => (
          <li key={`invite-${i.id}`} className="flex items-center gap-3 py-2.5">
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm">{i.email || "Invite link"}</div>
              <div className="text-[12.5px] text-[var(--muted)]">
                {ROLE_LABEL[i.role]}, not used yet, ends {day(i.expires_at)}
              </div>
            </div>
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => act(() => api.delete(`/projects/${projectId}/invites/${i.id}`))}
            >
              Cancel invite
            </Button>
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="text-[13px] text-[var(--danger)]">
          {error}
        </p>
      ) : null}
    </div>
  );
}
