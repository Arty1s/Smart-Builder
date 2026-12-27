"use client";

import React, { useState } from "react";
import { Plus } from "lucide-react";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Input from "@/components/ui/Input";
import PlatformIcon from "@/components/social/PlatformIcon";
import { errorText, social, when, type SocialAccount, type SocialHubData } from "@/lib/social";

type Form = { id: number | null; platform: string; name: string; page_url: string };

const STATUS = {
  connected: { label: "Logged in", variant: "success" },
  needs_login: { label: "Log in again", variant: "warning" },
  logged_out: { label: "No login saved", variant: "muted" },
} as const;

export default function Accounts({
  hub,
  onLive,
  onChanged,
  act,
}: {
  hub: SocialHubData;
  onLive: (purpose: "login", account: SocialAccount) => void;
  onChanged: () => void;
  act: (fn: () => Promise<unknown>) => Promise<void>;
}) {
  const [form, setForm] = useState<Form | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<SocialAccount | null>(null);

  const open = (a?: SocialAccount) => {
    setError(null);
    setForm(
      a
        ? { id: a.id, platform: a.platform, name: a.name, page_url: a.page_url || "" }
        : { id: null, platform: "linkedin", name: "", page_url: "" }
    );
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setSaving(true);
    setError(null);
    try {
      const body = { name: form.name.trim(), page_url: form.page_url.trim() || null };
      if (form.id) await social.updateAccount(form.id, body);
      else await social.createAccount({ platform: form.platform, ...body });
      setForm(null);
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const platform = hub.platforms.find((p) => p.key === form?.platform);

  return (
    <div className="space-y-4">
      {hub.accounts.length ? (
        <div className="flex justify-end">
          <Button onClick={() => open()}>
            <Plus size={15} /> Add account
          </Button>
        </div>
      ) : (
        <div className="surface">
          <EmptyState
            title="No accounts yet"
            description="Add the company accounts you want to plan posts for. Logging in to them here is optional."
            action={
              <Button onClick={() => open()}>
                <Plus size={15} /> Add account
              </Button>
            }
          />
        </div>
      )}

      {hub.accounts.length ? (
        <ul className="surface divide-y divide-[var(--border)]">
          {hub.accounts.map((a) => {
            const s = STATUS[a.status];
            return (
              <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:px-5">
                <PlatformIcon platform={a.platform} size={36} />
                <div className="min-w-[180px] flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{a.name}</span>
                    <Badge variant={s.variant}>{s.label}</Badge>
                  </div>
                  {a.last_published_at ? (
                    <div className="mt-0.5 text-[13px] text-[var(--muted)]">Last posted {when(a.last_published_at)}</div>
                  ) : null}
                </div>
                <div className="flex flex-wrap gap-1">
                  {a.status === "connected" ? (
                    <>
                      <Button size="sm" variant="ghost" disabled={!hub.browser.online} onClick={() => onLive("login", a)}>
                        Open
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => act(() => social.logoutAccount(a.id))}>
                        Log out
                      </Button>
                    </>
                  ) : (
                    <Button size="sm" variant="secondary" disabled={!hub.browser.online} onClick={() => onLive("login", a)}>
                      Log in
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => open(a)}>
                    Edit
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setRemoving(a)}>
                    Remove
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}

      <p className="max-w-2xl text-[13px] leading-relaxed text-[var(--muted)]">
        You can post from your own browser without logging in here. If you do log in, the hub can also open the site and fill the post
        in for you, and you press Post there. Keep those accounts set to English, because the hub finds buttons by their English
        names. Some platforms don’t like automated tools, so skip the login for any account you want to be careful with.
      </p>

      <Dialog open={!!form} onClose={() => setForm(null)} title={form?.id ? "Edit account" : "Add account"}>
        {form ? (
          <form onSubmit={save} className="space-y-4">
            {error ? <ErrorBanner message={error} /> : null}
            {!form.id ? (
              <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Platform">
                {hub.platforms.map((p) => (
                  <button
                    key={p.key}
                    type="button"
                    role="radio"
                    aria-checked={form.platform === p.key}
                    onClick={() => setForm({ ...form, platform: p.key, page_url: "" })}
                    className={`flex flex-col items-center gap-1.5 rounded-xl border p-3 text-[12.5px] ${
                      form.platform === p.key ? "border-[var(--accent)] bg-[var(--accent-subtle)]" : "border-[var(--border)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <PlatformIcon platform={p.key} size={26} />
                    {p.label}
                  </button>
                ))}
              </div>
            ) : null}
            <label className="block text-[13px] text-[var(--text-secondary)]">
              Name in the hub
              <Input className="mt-1.5" required maxLength={255} placeholder={`Skept on ${platform?.label}`} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </label>
            {platform?.page_hint ? (
              <label className="block text-[13px] text-[var(--text-secondary)]">
                Page link
                <Input className="mt-1.5" value={form.page_url} onChange={(e) => setForm({ ...form, page_url: e.target.value })} />
                <span className="mt-1 block text-[12px] text-[var(--muted)]">{platform.page_hint}</span>
              </label>
            ) : null}
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="ghost" onClick={() => setForm(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving || !form.name.trim()}>
                {form.id ? "Save" : "Add account"}
              </Button>
            </div>
          </form>
        ) : null}
      </Dialog>

      <Dialog
        open={!!removing}
        onClose={() => setRemoving(null)}
        title={`Remove ${removing?.name}?`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const a = removing!;
                setRemoving(null);
                void act(() => social.deleteAccount(a.id));
              }}
            >
              Remove
            </Button>
          </>
        }
      >
        The hub forgets its login and its posting history, and scheduled posts no longer go there. Nothing on {removing?.platform} changes.
      </Dialog>
    </div>
  );
}
