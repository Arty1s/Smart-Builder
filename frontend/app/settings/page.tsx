"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import type { Entitlement } from "@/lib/types";

const LANGS = ["en", "es", "fr", "de"];

export default function SettingsPage() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const [theme, setTheme] = useState<"dark" | "light">("dark");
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

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) {
      setIsAdmin(!!user.is_admin);
      const t = localStorage.getItem("theme") || "dark";
      setTheme(t === "light" ? "light" : "dark");
      document.documentElement.classList.toggle("light", t === "light");
      setLanguage(localStorage.getItem("language") || "en");
      setDefaultPolicy(localStorage.getItem("defaultPolicy") || "BALANCED");
      setPrivacy(localStorage.getItem("privacy") !== "false");
      setNotifications(localStorage.getItem("notifications") !== "false");
      setPrefs(localStorage.getItem("prefs") || "");
      (async () => {
        try {
          const r = await api.get<{ limits: Record<string, unknown> }>("/admin/limits");
          setBudget(String(r.limits?.budget ?? ""));
        } catch {}
        try { setEntitlement(await api.get<Entitlement>("/admin/entitlements")); } catch {}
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
    localStorage.setItem("theme", t);
    document.documentElement.classList.toggle("light", t === "light");
  };

  const savePrefs = async () => {
    localStorage.setItem("language", language);
    localStorage.setItem("defaultPolicy", defaultPolicy);
    localStorage.setItem("privacy", String(privacy));
    localStorage.setItem("notifications", String(notifications));
    localStorage.setItem("prefs", prefs);
    try {
      await api.put("/admin/limits", { limits: { budget: Number(budget) || 0 } });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save budget");
    }
  };

  const deleteConversation = async (id: number) => {
    if (!window.confirm("Delete this conversation?")) return;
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

  return (
    <div className="space-y-6 max-w-3xl">
      <h1 className="text-2xl font-semibold">Settings</h1>
      {error && <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">{error}</div>}

      <Card className="space-y-3">
        <h2 className="font-semibold">Profile</h2>
        <div className="text-sm">Email: {user.email}</div>
        <div className="text-sm">Name: {user.full_name || "n/a"}</div>
        <div className="text-sm">Organization: {user.organization_id ?? "n/a"}</div>
        <Button variant="danger" onClick={() => { logout(); router.replace("/login"); }}>Log out</Button>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Appearance</h2>
        <select className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm" value={theme} onChange={(e) => applyTheme(e.target.value as "dark" | "light")}>
          <option value="dark">Dark</option>
          <option value="light">Light</option>
        </select>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Language</h2>
        <select className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm" value={language} onChange={(e) => setLanguage(e.target.value)}>
          {LANGS.map((l) => <option key={l} value={l}>{l}</option>)}
        </select>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Default policy</h2>
        <select className="bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm" value={defaultPolicy} onChange={(e) => setDefaultPolicy(e.target.value)}>
          <option value="BALANCED">Balanced</option>
          <option value="CHEAP">Cheap</option>
          <option value="FAST">Fast</option>
          <option value="BEST_QUALITY">Best quality</option>
        </select>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Privacy</h2>
        <label className="text-sm"><input type="checkbox" checked={privacy} onChange={(e) => setPrivacy(e.target.checked)} className="mr-2" />Enable analytics/telemetry</label>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Notifications</h2>
        <label className="text-sm"><input type="checkbox" checked={notifications} onChange={(e) => setNotifications(e.target.checked)} className="mr-2" />Enable notifications</label>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Budget</h2>
        <Input value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="Budget limit" />
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Preferences</h2>
        <Input value={prefs} onChange={(e) => setPrefs(e.target.value)} placeholder="Preferences (JSON)" />
        <Button onClick={savePrefs}>Save settings</Button>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Conversation management</h2>
        {conversations.length === 0 ? (
          <EmptyState title="No conversations" />
        ) : (
          conversations.map((c) => (
            <div key={c.id} className="flex items-center justify-between border-b border-gray-800 py-2 text-sm">
              <div>{c.title || `Conversation #${c.id}`}</div>
              <Button variant="danger" onClick={() => deleteConversation(c.id)}>Delete</Button>
            </div>
          ))
        )}
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Sessions</h2>
        <p className="text-sm text-gray-500">Individual session listing is not exposed by backend (gap). You can revoke all sessions.</p>
        <Button variant="danger" onClick={revokeAllSessions}>Revoke all sessions</Button>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Subscription</h2>
        <div className="text-sm">Tier: {entitlement?.tier ?? "unknown"}</div>
        <div className="text-sm">Allowed modes: {entitlement?.allowed_modes?.join(", ") ?? "none"}</div>
        <p className="text-xs text-amber-400">Subscription prices are provisional (€) and subject to change.</p>
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">Org / team</h2>
        {!isAdmin ? (
          <p className="text-sm text-gray-500">Org/team management requires admin role (read-only for members).</p>
        ) : (
          <>
            <div className="text-sm">Orgs: {orgs.length}</div>
            <div className="text-sm">Members/users: {users.length}</div>
            {users.length === 0 ? <EmptyState title="No users" /> : users.map((u) => (
              <div key={u.id} className="text-sm border-b border-gray-800 py-1">
                {u.email} — admin={String(u.is_admin)} org={u.organization_id}
              </div>
            ))}
            <p className="text-xs text-gray-500">Invites endpoint not exposed (gap).</p>
          </>
        )}
      </Card>

      <Card className="space-y-3">
        <h2 className="font-semibold">API credentials (BYOK)</h2>
        {!isAdmin ? (
          <p className="text-sm text-gray-500">Provider creation requires admin role.</p>
        ) : (
          <form onSubmit={createProvider} className="flex gap-2 flex-wrap">
            <Input placeholder="Provider name" value={providerName} onChange={(e) => setProviderName(e.target.value)} />
            <Input placeholder="Base URL" value={providerUrl} onChange={(e) => setProviderUrl(e.target.value)} />
            <Input placeholder="API key (write-only)" value={providerKey} onChange={(e) => setProviderKey(e.target.value)} />
            <Button type="submit">Create provider</Button>
          </form>
        )}
      </Card>
    </div>
  );
}