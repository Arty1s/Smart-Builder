"use client";

import PageHeader from "@/components/ui/PageHeader";
import {
  BrainCircuit,
  CreditCard,
  KeyRound,
  Lock,
  Palette,
  Plug,
  Settings as SettingsIcon,
  ShieldCheck,
  UserRound,
  Users,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import TakeDownLink from "@/components/share/TakeDownLink";
import SharedLinks from "@/components/share/SharedLinks";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import Badge from "@/components/ui/Badge";
import Spinner from "@/components/ui/Spinner";
import Dialog from "@/components/ui/Dialog";
import IntegrationsPanel from "@/components/settings/IntegrationsPanel";
import type {
  ApiKeyCreated,
  ApiKeyPublic,
  AuthSession,
  BillingPlan,
  Entitlement,
  Invoice,
  Subscription,
  UsageSummary,
} from "@/lib/types";

const LANGS = ["en", "es", "fr", "de"];
const POLICIES = ["BALANCED", "CHEAP", "FAST", "BEST_QUALITY"];
const SECTIONS = [
  "General",
  "Appearance",
  "Intelligence",
  "Privacy",
  "Billing",
  "Security",
  "API keys",
  "Integrations",
  "Team",
] as const;
type Section = (typeof SECTIONS)[number];

const SECTION_ICONS: Record<Section, LucideIcon> = {
  General: UserRound,
  Appearance: Palette,
  Intelligence: BrainCircuit,
  Privacy: Lock,
  Billing: CreditCard,
  Security: ShieldCheck,
  "API keys": KeyRound,
  Integrations: Plug,
  Team: Users,
};

// Module scope on purpose: defined inside the page it would remount on every
// keystroke and the inputs it holds would lose focus.
function Row({ label, description, control, htmlFor }: { label: string; description?: string; control: React.ReactNode; htmlFor?: string }) {
  return (
    <div className="flex flex-col gap-3 border-b border-[var(--hairline)] py-4 first:pt-0 last:border-b-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <div className="min-w-0 sm:w-[40%] sm:shrink-0">
        {htmlFor ? <label htmlFor={htmlFor} className="text-sm font-medium">{label}</label> : <div className="text-sm font-medium">{label}</div>}
        {description && <div className="mt-0.5 text-[12.5px] text-[var(--muted)]">{description}</div>}
      </div>
      <div className="min-w-0 sm:flex sm:flex-1 sm:justify-end">{control}</div>
    </div>
  );
}

function fmtDate(value?: string | null): string {
  if (!value) return "never";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return String(value);
  }
}

function deviceLabel(ua?: string | null): string {
  if (!ua || !ua.trim()) return "Unknown device";
  if (/iPhone|iPad/i.test(ua)) return `Apple mobile — ${ua.slice(0, 48)}`;
  if (/Android/i.test(ua)) return `Android device — ${ua.slice(0, 48)}`;
  if (/Macintosh|Mac OS/i.test(ua)) return `Mac — ${ua.slice(0, 48)}`;
  if (/Windows/i.test(ua)) return `Windows — ${ua.slice(0, 48)}`;
  if (/Linux/i.test(ua)) return `Linux — ${ua.slice(0, 48)}`;
  return ua.slice(0, 80);
}

export default function SettingsPage() {
  const { user, loading, logout, refresh } = useAuth();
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

  // Security
  const [sessions, setSessions] = useState<AuthSession[]>([]);
  const [pendingSessionRevoke, setPendingSessionRevoke] = useState<number | null>(null);
  const [confirmRevokeAll, setConfirmRevokeAll] = useState(false);
  const [resetEmail, setResetEmail] = useState("");
  const [resetNotice, setResetNotice] = useState<{
    message: string;
    devToken?: string | null;
  } | null>(null);
  const [resetToken, setResetToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [verifyToken, setVerifyToken] = useState("");
  const [verifyDialog, setVerifyDialog] = useState(false);
  const [securityNotice, setSecurityNotice] = useState<string | null>(null);
  const [resendBusy, setResendBusy] = useState(false);
  const [resendNotice, setResendNotice] = useState<string | null>(null);

  // API keys
  const [apiKeys, setApiKeys] = useState<ApiKeyPublic[]>([]);
  const [keyName, setKeyName] = useState("");
  const [keyScopes, setKeyScopes] = useState<Record<string, boolean>>({
    read: true,
    execute: false,
  });
  // The full secret lives only in this dialog state and is cleared on close.
  const [revealedSecret, setRevealedSecret] = useState<ApiKeyCreated | null>(null);
  const [pendingKeyDelete, setPendingKeyDelete] = useState<number | null>(null);
  const [pendingKeyRotate, setPendingKeyRotate] = useState<number | null>(null);
  const [keyNotice, setKeyNotice] = useState<string | null>(null);

  // Billing
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [plansProvisional, setPlansProvisional] = useState(false);
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [pendingPlan, setPendingPlan] = useState<{
    kind: "subscribe" | "change";
    plan: BillingPlan;
  } | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const requested = new URLSearchParams(window.location.search).get("section");
      if (requested && (SECTIONS as readonly string[]).includes(requested)) {
        setSection(requested as Section);
      }
    }
  }, []);

  const loadSessions = async () => {
    try {
      const rows = await api.get<AuthSession[]>("/auth/sessions");
      setSessions(Array.isArray(rows) ? rows : []);
    } catch {
      setSessions([]);
    }
  };

  const loadKeys = async () => {
    try {
      const rows = await api.get<ApiKeyPublic[]>("/keys");
      setApiKeys(Array.isArray(rows) ? rows : []);
    } catch {
      setApiKeys([]);
    }
  };

  const loadBilling = async () => {
    try {
      const res = await api.get<any>("/billing/plans");
      const list = Array.isArray(res?.plans) ? res.plans : [];
      setPlans(list);
      setPlansProvisional(Boolean(res?.provisional));
    } catch {
      setPlans([]);
    }
    try {
      const sub = await api.get<Subscription>("/billing/subscription");
      setSubscription(sub && typeof sub === "object" && !Array.isArray(sub) ? sub : null);
    } catch {
      setSubscription(null);
    }
    try {
      const res = await api.get<{ invoices: Invoice[] }>("/billing/invoices");
      setInvoices(Array.isArray(res?.invoices) ? res.invoices : []);
    } catch {
      setInvoices([]);
    }
    try {
      const sum = await api.get<UsageSummary>("/billing/usage-summary");
      setUsage(sum && typeof sum === "object" && !Array.isArray(sum) ? sum : null);
    } catch {
      setUsage(null);
    }
  };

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
        await Promise.all([loadSessions(), loadKeys(), loadBilling()]);
      })();
    }
    // Depend on the id only: mocked/recreated user objects must not retrigger loads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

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
      await api.post("/providers", {
        name: providerName,
        base_url: providerUrl || undefined,
        api_key: providerKey || undefined,
      });
      setProviderName(""); setProviderUrl(""); setProviderKey("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create provider");
    }
  };

  // -- Security actions ------------------------------------------------------
  const revokeSession = async () => {
    const id = pendingSessionRevoke;
    setPendingSessionRevoke(null);
    if (id == null) return;
    try {
      await api.delete(`/auth/sessions/${id}`);
      setSessions((prev) => prev.filter((s) => s.id !== id));
      setSecurityNotice("Session revoked.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke session");
    }
  };

  const revokeAll = async () => {
    setConfirmRevokeAll(false);
    try {
      await api.post("/auth/sessions/revoke-all");
      setSessions([]);
      setSecurityNotice("All sessions revoked. Sign in again to continue.");
      logout();
      router.replace("/login");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke sessions");
    }
  };

  const requestReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setResetNotice(null);
    try {
      const res = await api.post<{ message?: string; dev_token?: string | null }>(
        "/auth/request-password-reset",
        { email: resetEmail }
      );
      // Generic message: the server never reveals whether the account exists.
      setResetNotice({
        message: res?.message || "If the account exists, check your email for a reset link.",
        devToken: res?.dev_token ?? null,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not request a reset");
    }
  };

  const doReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/auth/reset-password", {
        token: resetToken,
        new_password: newPassword,
      });
      setResetToken("");
      setNewPassword("");
      setSecurityNotice("Password changed. Other sessions were revoked.");
      await loadSessions();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reset password");
    }
  };

  const resendVerification = async () => {
    setResendBusy(true);
    setResendNotice(null);
    try {
      const res = await api.post<{ status: string; sent?: boolean; email_enabled?: boolean; message?: string }>(
        "/auth/email-verification/request"
      );
      if (res?.sent) setResendNotice("Verification email sent. Check your inbox.");
      else if (res?.email_enabled === false) setResendNotice("Email sending is not configured on this server.");
      else setResendNotice(res?.message || "Could not send the email right now.");
    } catch (e) {
      setResendNotice(e instanceof Error ? e.message : "Could not send the verification email");
    } finally {
      setResendBusy(false);
    }
  };

  const doVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.post("/auth/verify-email", { token: verifyToken });
      setVerifyDialog(false);
      setVerifyToken("");
      setSecurityNotice("Email verified.");
      // Refresh the user so the status badge updates (mocked in tests).
      try {
        await refresh?.(true);
      } catch {
        // keep the local notice; status will refresh on next navigation
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not verify email");
    }
  };

  // -- API key actions --------------------------------------------------------
  const createKey = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setKeyNotice(null);
    const scopes = Object.entries(keyScopes).filter(([, on]) => on).map(([name]) => name);
    if (!keyName.trim() || scopes.length === 0) {
      setError("Give the key a name and select at least one scope.");
      return;
    }
    try {
      const created = await api.post<ApiKeyCreated>("/keys", { name: keyName.trim(), scopes });
      setKeyName("");
      setRevealedSecret(created);
      await loadKeys();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create key");
    }
  };

  const rotateKey = async () => {
    const id = pendingKeyRotate;
    setPendingKeyRotate(null);
    if (id == null) return;
    try {
      const created = await api.post<ApiKeyCreated>(`/keys/${id}/rotate`);
      setRevealedSecret(created);
      await loadKeys();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to rotate key");
    }
  };

  const deleteKey = async () => {
    const id = pendingKeyDelete;
    setPendingKeyDelete(null);
    if (id == null) return;
    try {
      await api.delete(`/keys/${id}`);
      setApiKeys((prev) => prev.filter((k) => k.id !== id));
      setKeyNotice("Key revoked.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to revoke key");
    }
  };

  const copySecret = async () => {
    if (!revealedSecret) return;
    try {
      await navigator.clipboard?.writeText(revealedSecret.secret);
      setKeyNotice("Secret copied. Store it now — it will not be shown again.");
    } catch {
      setKeyNotice("Copy failed. Select the secret and copy it manually.");
    }
  };

  // -- Billing actions --------------------------------------------------------
  const runPlanAction = async () => {
    if (!pendingPlan) return;
    const { kind, plan } = pendingPlan;
    setPendingPlan(null);
    setError(null);
    try {
      const path = kind === "subscribe" ? "/billing/subscribe" : "/billing/change-plan";
      const res = await api.post<{ subscription?: Subscription }>(path, { plan: plan.plan });
      if (res?.subscription) setSubscription(res.subscription);
      await loadBilling();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Billing action failed");
    }
  };

  const cancelPlan = async () => {
    setConfirmCancel(false);
    try {
      const res = await api.post<{ subscription?: Subscription }>("/billing/cancel");
      if (res?.subscription) setSubscription(res.subscription);
      await loadBilling();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not cancel subscription");
    }
  };

  const reactivatePlan = async () => {
    try {
      const res = await api.post<{ subscription?: Subscription }>("/billing/reactivate");
      if (res?.subscription) setSubscription(res.subscription);
      await loadBilling();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not reactivate subscription");
    }
  };

  if (loading) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user) return null;

  const currentTier = (subscription?.tier || "unknown").toUpperCase();
  const isCanceled =
    !!subscription &&
    (["canceled", "expired"].includes(String(subscription.status).toLowerCase()) ||
      subscription.expired === true);

  return (
    <div className="space-y-8">
      <PageHeader title="Settings" description="Your account, workspace, billing and API access." icon={<SettingsIcon size={20} />} tone="violet" />
    <div className="flex flex-col gap-6 md:flex-row md:gap-8">
      <nav className="flex shrink-0 gap-1 overflow-x-auto md:w-52 md:flex-col md:space-y-0.5" aria-label="Settings sections">
        {SECTIONS.map((s) => {
          const Icon = SECTION_ICONS[s];
          return (
          <button
            key={s}
            onClick={() => setSection(s)}
            aria-current={section === s ? "page" : undefined}
            className={`nav-item flex items-center gap-2.5 whitespace-nowrap rounded-xl px-3 py-2 text-left text-sm font-medium md:w-full ${
              section === s ? "text-[var(--text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]"
            }`}
          >
            <Icon size={16} className={section === s ? "text-[#9dbbff]" : ""} aria-hidden="true" />
            {s}
          </button>
          );
        })}
      </nav>

      <div className="flex-1 min-w-0">
        <h2 className="text-lg font-semibold mb-4">{section}</h2>
        {error && <div role="alert" className="text-sm text-red-600 dark:text-red-400 bg-red-500/10 border border-red-500/30 rounded px-3 py-2 mb-4">{error}</div>}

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
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-xl px-3 py-2 text-sm"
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
            )}
            <div className="pt-3">
              <div className="text-sm font-medium mb-2">Conversation management</div>
              {conversations.length === 0 ? (
                <EmptyState title="No conversations" />
              ) : (
                <div className="max-h-[300px] overflow-y-auto pr-2">
                {conversations.map((c) => (
                  <div key={c.id} className="flex items-center justify-between gap-3 border-b border-[var(--hairline)] py-2 text-sm">
                    <div>{c.title || `Conversation #${c.id}`}</div>
                    <Button variant="danger" size="sm" onClick={() => setConfirmConvId(c.id)}>Delete</Button>
                  </div>
                ))}
                </div>
              )}
            </div>
          </Card>
        )}

        {section === "Appearance" && (
          <Card>
            <Row
              label="Theme"
              htmlFor="theme"
              description="Skept uses a dark theme."
              control={
                <span id="theme" className="rounded-md border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-sm">
                  Dark
                </span>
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
                  className="bg-[var(--panel)] border border-[var(--border)] rounded-xl px-3 py-2 text-sm"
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
              control={<input type="checkbox" className="switch" aria-label="Analytics / telemetry" checked={privacy} onChange={(e) => setPrivacy(e.target.checked)} />}
            />
            <Row
              label="Notifications"
              description="Stored in this browser"
              control={<input type="checkbox" className="switch" aria-label="Notifications" checked={notifications} onChange={(e) => setNotifications(e.target.checked)} />}
            />
          </Card>
        )}

        {section === "Billing" && (
          <div className="space-y-4">
            {subscription?.test_mode === true && (
              <div role="status" className="text-sm rounded-xl border border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400 px-3 py-2">
                Test mode — no real charges. Subscriptions and invoices here are records only.
              </div>
            )}

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Current subscription</h2>
              {subscription ? (
                <>
                  <dl className="text-sm space-y-1">
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Plan:</dt><dd>{currentTier}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Status:</dt><dd>{subscription.status}{isCanceled ? " (canceled)" : ""}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Period ends:</dt><dd>{fmtDate(subscription.current_period_end)}</dd></div>
                    <div className="flex gap-2"><dt className="text-[var(--muted)]">Access:</dt><dd>{subscription.access_allowed ? "active" : "inactive"}</dd></div>
                  </dl>
                  <div className="flex gap-2 flex-wrap mt-3">
                    {!isCanceled && !subscription.cancel_at_period_end && (
                      <Button size="sm" variant="secondary" onClick={() => setConfirmCancel(true)}>Cancel subscription</Button>
                    )}
                    {(isCanceled || subscription.cancel_at_period_end) && (
                      <Button size="sm" onClick={reactivatePlan}>Reactivate</Button>
                    )}
                  </div>
                </>
              ) : (
                <EmptyState title="No subscription data" description="Subscription state is not available yet." />
              )}
              {plansProvisional && (
                <p className="text-xs text-amber-600 dark:text-amber-400 mt-3">
                  Prices are provisional business assumptions and subject to change.
                </p>
              )}
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Plans</h2>
              {plans.length === 0 ? (
                <EmptyState title="No plans available" description="The plans endpoint returned no plans." />
              ) : (
                <div className="grid gap-3 md:grid-cols-3">
                  {plans.map((plan) => {
                    const isCurrent = currentTier === String(plan.tier || plan.name).toUpperCase();
                    return (
                      <div key={plan.plan} className={isCurrent ? "tile tone-blue p-4 text-sm" : "rounded-[18px] border border-[var(--hairline-strong)] p-4 text-sm"}>
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold">{plan.name}</span>
                          {isCurrent && <Badge variant="accent">Current</Badge>}
                        </div>
                        <div className="mt-2 text-[28px] font-semibold tracking-[-0.03em]">€{Number(plan.price_eur).toFixed(2)}<span className="text-xs text-[var(--muted)] font-normal"> / month</span></div>
                        {(plan.provisional || plansProvisional) && (
                          <div className="mt-1"><Badge variant="warning">Provisional</Badge></div>
                        )}
                        <div className="text-xs text-[var(--muted)] mt-2">
                          Modes: {plan.modes?.join(", ") || "none"}
                        </div>
                        {!isCurrent && (
                          <Button
                            size="sm"
                            className="mt-4 w-full"
                            onClick={() =>
                              setPendingPlan({
                                kind: isCanceled || !subscription ? "subscribe" : "change",
                                plan,
                              })
                            }
                          >
                            {isCanceled || !subscription ? "Subscribe" : "Change plan"}
                          </Button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Invoices</h2>
              {invoices.length === 0 ? (
                <EmptyState title="No invoices" description="Invoices appear after a test subscription change." />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--hairline)]">
                      <th className="py-2">ID</th><th className="py-2">Period</th>
                      <th className="py-2">Amount</th><th className="py-2">Status</th><th className="py-2">Mode</th>
                    </tr>
                  </thead>
                  <tbody>
                    {invoices.map((inv) => (
                      <tr key={inv.id} className="border-b border-[var(--hairline)]">
                        <td className="py-2">#{inv.id}</td>
                        <td className="py-2">{fmtDate(inv.period_start)} — {fmtDate(inv.period_end)}</td>
                        <td className="py-2">€{Number(inv.amount_eur ?? 0).toFixed(2)}</td>
                        <td className="py-2">{inv.status ?? "unknown"}</td>
                        <td className="py-2"><Badge variant="warning">Test</Badge></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Usage this period</h2>
              {usage ? (
                <dl className="text-sm space-y-1">
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Tokens:</dt><dd>{usage.total_tokens ?? usage.tokens ?? 0}</dd></div>
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Estimated cost:</dt><dd>{Number(usage.total_cost ?? usage.estimated_cost ?? 0).toFixed(4)}</dd></div>
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Executions:</dt><dd>{usage.executions_count ?? usage.executions ?? 0}</dd></div>
                  <div className="flex gap-2"><dt className="text-[var(--muted)]">Period:</dt><dd>{fmtDate(usage.period_start)} — {fmtDate(usage.period_end)}</dd></div>
                </dl>
              ) : (
                <EmptyState title="No usage data" description="Usage records appear after executions run." />
              )}
            </Card>
          </div>
        )}

        {section === "Security" && (
          <div className="space-y-4">
            <Card>
              <div className="flex items-center justify-between gap-2 mb-2">
                <h2 className="font-semibold">Sessions</h2>
                <Button size="sm" variant="danger" onClick={() => setConfirmRevokeAll(true)}>
                  Revoke all
                </Button>
              </div>
              {securityNotice && <p role="status" className="text-xs text-[var(--muted)] mb-2">{securityNotice}</p>}
              {sessions.length === 0 ? (
                <EmptyState title="No sessions recorded" description="Sign in on a device to see it here." />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--hairline)]">
                      <th className="py-2">Device</th><th className="py-2">IP</th>
                      <th className="py-2">Last seen</th><th className="py-2">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sessions.map((s) => (
                      <tr key={s.id} className="border-b border-[var(--hairline)]">
                        <td className="py-2">{deviceLabel(s.user_agent)}</td>
                        <td className="py-2">{s.ip || "unknown"}</td>
                        <td className="py-2">{fmtDate(s.last_seen_at || s.created_at)}</td>
                        <td className="py-2">
                          <Button size="sm" variant="danger" onClick={() => setPendingSessionRevoke(s.id)}>Revoke</Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Password</h2>
              <form onSubmit={requestReset} className="flex gap-2 flex-wrap items-end">
                <div className="min-w-[220px] flex-1">
                  <label htmlFor="reset-email" className="text-xs text-[var(--muted)]">Account email</label>
                  <Input id="reset-email" type="email" value={resetEmail} onChange={(e) => setResetEmail(e.target.value)} placeholder="you@example.com" />
                </div>
                <Button type="submit" size="sm" disabled={!resetEmail.trim()}>Request reset link</Button>
              </form>
              {resetNotice && (
                <div role="status" className="mt-3 text-xs border border-[var(--border)] rounded-md p-2 space-y-1">
                  <div>{resetNotice.message}</div>
                  {resetNotice.devToken && (
                    <div className="font-mono break-all">
                      Dev token (backend returned it): <code>{resetNotice.devToken}</code>
                    </div>
                  )}
                </div>
              )}
              <form onSubmit={doReset} className="mt-4 space-y-2 border-t border-[var(--border)] pt-3">
                <div className="text-sm font-medium">Have a reset token?</div>
                <div className="flex gap-2 flex-wrap">
                  <Input aria-label="Reset token" value={resetToken} onChange={(e) => setResetToken(e.target.value)} placeholder="Reset token" className="flex-1 min-w-[180px]" />
                  <Input aria-label="New password" type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="New password" />
                  <Button type="submit" size="sm" disabled={!resetToken.trim() || !newPassword}>Set new password</Button>
                </div>
              </form>
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Email verification</h2>
              <Row
                label="Status"
                description="Verification does not block sign-in"
                control={
                  <Badge variant={user.is_verified === true ? "success" : user.is_verified === false ? "warning" : "muted"}>
                    {user.is_verified === true ? "Verified" : user.is_verified === false ? "Not verified" : "Unknown"}
                  </Badge>
                }
              />
              <Row
                label="Verify with a token"
                description="Paste the token from your verification email"
                control={<Button size="sm" variant="secondary" onClick={() => setVerifyDialog(true)}>Verify</Button>}
              />
              {user.is_verified !== true && user.verification_token && (
                <p className="text-xs text-[var(--muted)] mt-2 font-mono break-all">
                  Dev token: <code>{user.verification_token}</code>
                </p>
              )}
              <Row
                label="Resend verification email"
                description="Sends a fresh verification link and token to your address"
                control={
                  <Button size="sm" variant="secondary" onClick={resendVerification} disabled={resendBusy}>
                    {resendBusy ? "Sending…" : "Resend email"}
                  </Button>
                }
              />
              {resendNotice && (
                <p role="status" className="text-xs text-[var(--muted)] mt-2">{resendNotice}</p>
              )}
            </Card>
          </div>
        )}

        {section === "API keys" && (
          <div className="space-y-4">
            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Create an API key</h2>
              <p className="text-xs text-[var(--muted)] mb-3">
                Keys authenticate external callers on <code>/api/v1</code> only. The secret is shown once.
              </p>
              <form onSubmit={createKey} className="space-y-3">
                <Input aria-label="Key name" placeholder="Key name" value={keyName} onChange={(e) => setKeyName(e.target.value)} />
                <div className="flex gap-4 text-sm">
                  {["read", "execute"].map((scope) => (
                    <label key={scope} className="inline-flex items-center gap-2 capitalize">
                      <input
                        type="checkbox"
                        checked={!!keyScopes[scope]}
                        onChange={(e) => setKeyScopes((prev) => ({ ...prev, [scope]: e.target.checked }))}
                      />
                      {scope}
                    </label>
                  ))}
                </div>
                <Button type="submit" size="sm">Create key</Button>
              </form>
              {keyNotice && <p role="status" className="text-xs text-[var(--muted)] mt-2">{keyNotice}</p>}
            </Card>

            <Card>
              <h2 className="mb-3 text-[15px] font-semibold">Your keys</h2>
              {apiKeys.length === 0 ? (
                <EmptyState title="No API keys" description="Create a key above to call the external API." />
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-[var(--muted)] border-b border-[var(--hairline)]">
                      <th className="py-2">Name</th><th className="py-2">Prefix</th>
                      <th className="py-2">Scopes</th><th className="py-2">Last used</th>
                      <th className="py-2">Status</th><th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {apiKeys.map((key) => (
                      <tr key={key.id} className="border-b border-[var(--hairline)]">
                        <td className="py-2">{key.name}</td>
                        <td className="py-2 font-mono text-xs">{key.key_prefix}</td>
                        <td className="py-2">{key.scopes?.join(", ") || "none"}</td>
                        <td className="py-2">{fmtDate(key.last_used_at)}</td>
                        <td className="py-2">
                          <Badge variant={key.is_active === false ? "danger" : "success"}>
                            {key.is_active === false ? "inactive" : "active"}
                          </Badge>
                        </td>
                        <td className="py-2 flex gap-2">
                          <Button size="sm" variant="secondary" onClick={() => setPendingKeyRotate(key.id)}>Rotate</Button>
                          <Button size="sm" variant="danger" onClick={() => setPendingKeyDelete(key.id)}>Delete</Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="text-xs text-[var(--muted)] mt-3">
                Secrets are never listed again. Only the prefix is stored for display.
              </p>
            </Card>
          </div>
        )}

        {section === "Integrations" && <IntegrationsPanel />}

        {section === "Team" && (
          <div className="space-y-4">
          <Card>
            <h2 className="mb-3 font-semibold">Your public links</h2>
            <SharedLinks />
          </Card>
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
                      <div key={u.id} className="text-sm border-b border-[var(--hairline)] py-1">
                        {u.email} — {u.is_admin ? "Admin" : "Member"}
                      </div>
                    ))
                  )}
                </div>
                <TakeDownLink />
                <p className="text-xs text-[var(--muted)] mt-3">
                  To work on something together, open a project and press Share.
                </p>
              </>
            )}
          </Card>
          </div>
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

      <Dialog
        open={pendingSessionRevoke != null}
        onClose={() => setPendingSessionRevoke(null)}
        title="Revoke this session?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setPendingSessionRevoke(null)}>Cancel</Button>
            <Button variant="danger" onClick={revokeSession}>Revoke</Button>
          </>
        }
      >
        That device will need to sign in again.
      </Dialog>

      <Dialog
        open={confirmRevokeAll}
        onClose={() => setConfirmRevokeAll(false)}
        title="Revoke all sessions?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmRevokeAll(false)}>Cancel</Button>
            <Button variant="danger" onClick={revokeAll}>Revoke all</Button>
          </>
        }
      >
        Every signed-in device will be signed out, including this one.
      </Dialog>

      <Dialog
        open={verifyDialog}
        onClose={() => setVerifyDialog(false)}
        title="Verify email"
        footer={
          <>
            <Button variant="secondary" onClick={() => setVerifyDialog(false)}>Cancel</Button>
            <Button onClick={doVerify} disabled={!verifyToken.trim()}>Verify</Button>
          </>
        }
      >
        <form onSubmit={doVerify}>
          <label htmlFor="verify-token" className="text-xs text-[var(--muted)]">Verification token</label>
          <Input id="verify-token" value={verifyToken} onChange={(e) => setVerifyToken(e.target.value)} placeholder="Token" />
        </form>
      </Dialog>

      <Dialog
        open={revealedSecret !== null}
        onClose={() => { setRevealedSecret(null); setKeyNotice(null); }}
        title="Copy your new secret"
        footer={
          <>
            <Button variant="secondary" onClick={copySecret}>Copy</Button>
            <Button onClick={() => { setRevealedSecret(null); setKeyNotice(null); }}>Done</Button>
          </>
        }
      >
        <p className="text-xs text-red-600 dark:text-red-400 mb-2">
          This secret is shown once. It cannot be retrieved later — store it now.
        </p>
        <code className="block font-mono text-xs bg-[var(--bg)] border border-[var(--border)] rounded p-2 break-all">
          {revealedSecret?.secret}
        </code>
      </Dialog>

      <Dialog
        open={pendingKeyRotate != null}
        onClose={() => setPendingKeyRotate(null)}
        title="Rotate this key?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setPendingKeyRotate(null)}>Cancel</Button>
            <Button variant="danger" onClick={rotateKey}>Rotate</Button>
          </>
        }
      >
        The current secret stops working and a new one is shown once.
      </Dialog>

      <Dialog
        open={pendingKeyDelete != null}
        onClose={() => setPendingKeyDelete(null)}
        title="Revoke this key?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setPendingKeyDelete(null)}>Cancel</Button>
            <Button variant="danger" onClick={deleteKey}>Revoke</Button>
          </>
        }
      >
        Callers using this key will lose access immediately.
      </Dialog>

      <Dialog
        open={pendingPlan != null}
        onClose={() => setPendingPlan(null)}
        title={pendingPlan?.kind === "change" ? "Change plan?" : "Start subscription?"}
        footer={
          <>
            <Button variant="secondary" onClick={() => setPendingPlan(null)}>Cancel</Button>
            <Button onClick={runPlanAction}>Confirm</Button>
          </>
        }
      >
        <p>
          Move to <strong>{pendingPlan?.plan.name}</strong> (€{Number(pendingPlan?.plan.price_eur ?? 0).toFixed(2)}/month).
          {" "}Prices are provisional; in test mode no real charges occur.
        </p>
      </Dialog>

      <Dialog
        open={confirmCancel}
        onClose={() => setConfirmCancel(false)}
        title="Cancel subscription?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmCancel(false)}>Keep plan</Button>
            <Button variant="danger" onClick={cancelPlan}>Cancel at period end</Button>
          </>
        }
      >
        Access continues until the current period ends. You can reactivate before then.
      </Dialog>
    </div>
    </div>
  );
}
