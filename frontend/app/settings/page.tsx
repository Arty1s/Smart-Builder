"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import Select from "@/components/ui/Select";
import Dialog from "@/components/ui/Dialog";
import type { Entitlement } from "@/lib/types";

const LANGS = ["en", "es", "fr", "de"];
const POLICIES = ["BALANCED", "CHEAP", "FAST", "BEST_QUALITY"];
const SECTIONS = ["General", "Appearance", "Intelligence", "Privacy", "Subscription", "Security", "Team"] as const;
type Section = (typeof SECTIONS)[number];

export default function SettingsPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [section, setSection] = useState<Section>("General");
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const { setTheme: setGlobalTheme, theme: globalTheme } = useTheme();
  const [language, setLanguage] = useState("en");
  const [defaultPolicy, setDefaultPolicy] = useState("BALANCED");
  const [privacy, setPrivacy] = useState(true);
  const [notifications, setNotifications] = useState(true);
  const [budget, setBudget] = useState("");
  const [prefs, setPrefs] = useState("");
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [conversations, setConversations] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [orgs, setOrgs] = useState<any[]>([]);
  const [providerName, setProviderName] = useState("");
  const [providerUrl, setProviderUrl] = useState("");
  const [providerKey, setProviderKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [confirmConvId, setConfirmConvId] = useState<number | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) {
      setIsAdmin(!!user.is_admin);
      const t = globalTheme === "light" ? "light" : "dark";
      setTheme(t);
      setLanguage(localStorage.getItem("language") || "en");
      setDefaultPolicy(localStorage.getItem("defaultPolicy") || "BALANCED");
      setPrivacy(localStorage.getItem("privacy") !== "false");
      setNotifications(localStorage.getItem("notifications") !== "false");
      setPrefs(localStorage.getItem("prefs") || "");
      (async () => {
        if (user.is_admin) {
          try {
            const r = await api.get<any>("/admin/limits");
            setBudget(String(r?.limits?.budget ?? ""));
          } catch {}
          try {
            const e = await api.get<any>("/admin/entitlements");
            setEntitlement(e && typeof e === "object" && !Array.isArray(e) ? e : null);
          } catch {}
        }
        try { setConversations(await api.get<any[]>("/conversations")); } catch {}
        if (user.is_admin) {
          try { setUsers(await api.get<any[]>("/admin/users")); } catch {}
          try { setOrgs(await api.get<any[]>("/admin/orgs")); } catch {}
        }
      })();
    }
  }, [user]);

  const applyTheme = (t: "dark" | "light") => {
    setTheme(t);
    setGlobalTheme(t);
  };

  const savePrefs = async () => {
    localStorage.setItem("language", language);
    localStorage.setItem("defaultPolicy", defaultPolicy);
    localStorage.setItem("privacy", String(privacy));
    localStorage.setItem("notifications", String(notifications));
    localStorage.setItem("prefs", prefs);
    if (isAdmin) {
      try {
        await api.put("/admin/limits", { limits: { budget: Number(budget) || 0 } });
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to save budget");
      }
    }
  };

  const deleteConversation = async (id: number) => {
    setConfirmConvId(id);
  };
  const confirmDeleteConversation = async () => {
    const id = confirmConvId;
    setConfirmConvId(null);
    if (id == null) return;
    try {
      await api.delete(`/conversations/${id}`);
      setConversations((prev) => prev.filter((c) => c.id !== id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete conversation");
    }
  };

  const createProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!providerName.trim()) return;
    try {
      await api.post("/providers", { name: providerName, base_url: providerUrl || undefined, api_key: providerKey || undefined });
      setProviderName(""); setProviderUrl(""); setProviderKey("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create provider");
    }
  };

  const revokeAllSessions = async () => {
    try {
      await api.post("/auth/logout");
      logout();
      router.replace("/login");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke sessions");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const Row = ({ label, description, control, htmlFor }: { label: string; description?: string; control: React.ReactNode; htmlFor?: string }) => (
    <div className="flex items-center justify-between gap-4 py-3 border-b border-[var(--border)] last:border-b-0">
      <div className="min-w-0">
        {htmlFor ? <label htmlFor={htmlFor} className="text-sm font-medium">{label}</label> : <div className="text-sm font-medium">{label}</div>}
        {description && <div className="text-xs text-[var(--muted)] mt-0.5">{description}</div>}
      </div>
      <div className="shrink-0">{control}</div>
    </div>
  );

  return (
    <div className="flex gap-6">
      <nav className="w-48 shrink-0 space-y-1">
        {SECTIONS.map((s) => (
          <button
            key={s}
            onClick={() => setSection(s)}
            className={`block w-full text-left px-3 py-2 rounded-md text-sm ${
              section === s
                ? "bg-[var(--accent)]/15 text-[var(--accent)] font-medium"
                : "text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--panel)]"
            }`}
          >
            {s}
          </button>
        ))}
      </nav>

      <div className="flex-1 min-w-0">
        <h1 className="text-2xl font-semibold mb-4">Settings</h1>
        {error && <div className="text-sm text-red-600 dark:text-red-400 bg-red-500/10 border border-red-500/30 rounded px-3 py-2 mb-4">{error}</div>}

        {section === "General" && (
          <Card>
            <Row label="Email" description="Account email" control={<span className="text-sm text-[var(--muted)]">{user.email}</span>} />
            <Row label="Name" description="Display name" control={<span className="text-sm text-[var(--muted)]">{user.full_name || "n/a"}</span>} />
            <Row label="Organization" description="Current organization" control={<span className="text-sm text-[var(--muted)]">{user.organization_id ?? "n/a"}</span>} />
            <Row
              label="Language"
              description="Stored in this browser"
              htmlFor="language"
              control={
                <select
                  id="language"
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                >
                  {LANGS.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              }
            />
            <Row
              label="Preferences"
              description="Free-form preferences (stored locally)"
              htmlFor="prefs"
              control={<Input id="prefs" value={prefs} onChange={(e) => setPrefs(e.target.value)} placeholder="Preferences" className="w-48" />}
            />
            <Row
              label="Save settings"
              description="Persist language, policy, privacy and budget"
              control={<Button size="sm" onClick={savePrefs}>Save</Button>}
            />
            {isAdmin && (
              <>
                <Row
                  label="Create provider (BYOK)"
                  description="Admin only"
                  control={
                    <form onSubmit={createProvider} className="flex gap-2 flex-wrap justify-end">
                      <Input id="providerName" placeholder="Name" value={providerName} onChange={(e) => setProviderName(e.target.value)} className="w-32" />
                      <Input id="providerUrl" placeholder="Base URL" value={providerUrl} onChange={(e) => setProviderUrl(e.target.value)} className="w-40" />
                      <Input id="providerKey" placeholder="API key" value={providerKey} onChange={(e) => setProviderKey(e.target.value)} className="w-32" />
                      <Button type="submit" size="sm">Create</Button>
                    </form>
                  }
                />
              </>
            )}
            <div className="pt-3">
              <div className="text-sm font-medium mb-2">Conversation management</div>
              {conversations.length === 0 ? (
                <EmptyState title="No conversations" />
              ) : (
                conversations.map((c) => (
                  <div key={c.id} className="flex items-center justify-between border-b border-[var(--border)] py-2 text-sm">
                    <div>{c.title || `Conversation #${c.id}`}</div>
                    <Button variant="danger" size="sm" onClick={() => deleteConversation(c.id)}>Delete</Button>
                  </div>
                ))
              )}
            </div>
          </Card>
        )}

        {section === "Appearance" && (
          <Card>
            <Row
              label="Theme"
              htmlFor="theme"
              description="Dark or light"
              control={
                <select
                  id="theme"
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
                  value={theme}
                  onChange={(e) => applyTheme(e.target.value as "dark" | "light")}
                >
                  <option value="dark">Dark</option>
                  <option value="light">Light</option>
                </select>
              }
            />
          </Card>
        )}

        {section === "Intelligence" && (
          <Card>
            <Row
              label="Default routing policy"
              htmlFor="defaultPolicy"
              description="Stored in this browser"
              control={
                <select
                  id="defaultPolicy"
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm"
                  value={defaultPolicy}
                  onChange={(e) => setDefaultPolicy(e.target.value)}
                >
                  {POLICIES.map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
              }
            />
          </Card>
        )}

        {section === "Privacy" && (
          <Card>
            <Row
              label="Analytics / telemetry"
              description="Stored in this browser"
              control={<input type="checkbox" checked={privacy} onChange={(e) => setPrivacy(e.target.checked)} />}
            />
            <Row
              label="Notifications"
              description="Stored in this browser"
              control={<input type="checkbox" checked={notifications} onChange={(e) => setNotifications(e.target.checked)} />}
            />
          </Card>
        )}

        {section === "Subscription" && (
          <Card>
            <Row label="Tier" description="Current subscription tier" control={<span className="text-sm">{entitlement?.tier ?? "unknown"}</span>} />
            <Row label="Allowed modes" description="Permitted execution modes" control={<span className="text-sm">{entitlement?.allowed_modes?.join(", ") ?? "none"}</span>} />
            <Row
              label="Budget limit"
              htmlFor="budget"
              description={isAdmin ? "Monthly spending cap in USD" : "Managed by your workspace admin"}
              control={<Input id="budget" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="Budget limit" className="w-32" disabled={!isAdmin} />}
            />
            <Row
              label="Upgrade plan"
              description="Coming soon"
              control={<Button size="sm" disabled>Coming soon</Button>}
            />
            <p className="text-xs text-amber-600 dark:text-amber-400 mt-2">Subscription prices are provisional and subject to change.</p>
          </Card>
        )}

        {section === "Security" && (
          <Card>
            <Row
              label="Revoke all sessions"
              description="Signs out all devices"
              control={<Button variant="danger" size="sm" onClick={revokeAllSessions}>Revoke all</Button>}
            />
            <Row
              label="Per-session revoke"
              description="Not available yet"
              control={<span className="text-xs text-[var(--muted)]" title="Not available yet">Not available yet</span>}
            />
            <Row
              label="Change password"
              description="Coming soon"
              control={<Button size="sm" disabled>Coming soon</Button>}
            />
          </Card>
        )}

        {section === "Team" && (
          <Card>
            {!isAdmin ? (
              <p className="text-sm text-[var(--muted)]">Org/team management requires admin role (read-only for members).</p>
            ) : (
              <>
                <Row label="Organizations" description="Read only list" control={<span className="text-sm">{orgs.length}</span>} />
                <Row label="Members / users" description="Read only list" control={<span className="text-sm">{users.length}</span>} />
                <div className="pt-3 space-y-1">
                  {users.length === 0 ? (
                    <EmptyState title="No users" />
                  ) : (
                    users.map((u) => (
                      <div key={u.id} className="text-sm border-b border-[var(--border)] py-1">
                        {u.email} — {u.is_admin ? "Admin" : "Member"}
                      </div>
                    ))
                  )}
                </div>
                <p className="text-xs text-[var(--muted)] mt-3">
                  Inviting members isn&apos;t available yet.
                </p>
                <div className="mt-3">
                  <Button size="sm" disabled>Invite member (Coming soon)</Button>
                </div>
              </>
            )}
          </Card>
        )}
      </div>
      <Dialog
        open={confirmConvId != null}
        onClose={() => setConfirmConvId(null)}
        title="Delete conversation?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmConvId(null)}>Cancel</Button>
            <Button variant="danger" onClick={confirmDeleteConversation}>Delete</Button>
          </>
        }
      >
        This action cannot be undone.
      </Dialog>
    </div>
  );
}

