"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { Conversation, Model, Project, User } from "@/lib/types";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Spinner from "@/components/ui/Spinner";
import ErrorBanner from "@/components/ui/ErrorBanner";
import EmptyState from "@/components/ui/EmptyState";

const PINS_KEY = "skept:pinned_conversations";
const COLLAPSED_KEY = "skept:sidebar_collapsed";

function loadPins(): Set<number> {
  try {
    const raw = localStorage.getItem(PINS_KEY);
    if (!raw) return new Set();
    const arr = JSON.parse(raw);
    if (Array.isArray(arr)) return new Set(arr.map(Number).filter((n) => Number.isFinite(n)));
  } catch {
    // ignore
  }
  return new Set();
}

function savePins(pins: Set<number>) {
  try {
    localStorage.setItem(PINS_KEY, JSON.stringify(Array.from(pins)));
  } catch {
    // ignore
  }
}

function Icon({ name }: { name: string }) {
  const common = { width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  switch (name) {
    case "plus":
      return (
        <svg {...common}>
          <path d="M12 5v14M5 12h14" />
        </svg>
      );
    case "search":
      return (
        <svg {...common}>
          <circle cx="11" cy="11" r="7" />
          <path d="m21 21-4.3-4.3" />
        </svg>
      );
    case "chat":
      return (
        <svg {...common}>
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      );
    case "folder":
      return (
        <svg {...common}>
          <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
        </svg>
      );
    case "cpu":
      return (
        <svg {...common}>
          <rect x="7" y="7" width="10" height="10" rx="1" />
          <path d="M9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3" />
        </svg>
      );
    case "chart":
      return (
        <svg {...common}>
          <path d="M3 3v18h18" />
          <path d="M7 16l4-4 4 4 5-6" />
        </svg>
      );
    case "settings":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      );
    case "shield":
      return (
        <svg {...common}>
          <path d="M12 2l8 4v6c0 5-3.5 9-8 10-4.5-1-8-5-8-10V6z" />
        </svg>
      );
    case "pin":
      return (
        <svg {...common} fill="currentColor" stroke="none">
          <path d="M12 2l3 6 6 1-4.5 4 1 6-5.5-3-5.5 3 1-6L3 9l6-1z" />
        </svg>
      );
    case "chevron":
      return (
        <svg {...common}>
          <path d="M15 18l-6-6 6-6" />
        </svg>
      );
    default:
      return null;
  }
}

export default function Sidebar() {
  const { user, loading: authLoading, logout } = useAuth();
  const pathname = usePathname() || "";
  const router = useRouter();

  const [collapsed, setCollapsed] = useState(false);
  const [query, setQuery] = useState("");
  const [pins, setPins] = useState<Set<number>>(new Set());
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [loadingData, setLoadingData] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    try {
      setCollapsed(localStorage.getItem(COLLAPSED_KEY) === "1");
    } catch {
      // ignore
    }
    setPins(loadPins());
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0");
    } catch {
      // ignore
    }
  }, [collapsed]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    (async () => {
      setLoadingData(true);
      setError(null);
      try {
        const [convs, projs, mods] = await Promise.all([
          api.get<Conversation[]>("/conversations"),
          api.get<Project[]>("/projects"),
          api.get<Model[]>("/models"),
        ]);
        if (cancelled) return;
        setConversations(Array.isArray(convs) ? convs : []);
        setProjects(Array.isArray(projs) ? projs : []);
        setModels(Array.isArray(mods) ? mods : []);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to load");
      } finally {
        if (!cancelled) setLoadingData(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) return;
      if (e.key === "/") {
        e.preventDefault();
        const el = document.getElementById("skept-sidebar-search") as HTMLInputElement | null;
        el?.focus();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const togglePin = (id: number) => {
    setPins((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      savePins(next);
      return next;
    });
  };

  const filteredConversations = useMemo(() => {
    const q = query.trim().toLowerCase();
    let list = conversations;
    if (q) {
      list = list.filter((c) => (c.title || "").toLowerCase().includes(q));
    }
    const pinned = list.filter((c) => pins.has(c.id));
    const rest = list.filter((c) => !pins.has(c.id));
    return { pinned, rest };
  }, [conversations, query, pins]);

  const filteredProjects = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) => (p.name || "").toLowerCase().includes(q));
  }, [projects, query]);

  const isActive = (href: string) => pathname === href || pathname.startsWith(href + "/");

  const width = collapsed ? "w-16 min-w-16" : "w-[264px] min-w-[264px]";

  const hide =
    pathname === "/" ||
    pathname.startsWith("/pricing") ||
    pathname.startsWith("/faq") ||
    pathname.startsWith("/login");

  if (hide) return null;

  if (authLoading) {
    return <aside className={`${width} shrink-0 border-r border-[var(--border)] bg-[var(--panel)]`} />;
  }

  if (!user) {
    // still render minimal shell for unauthenticated (login page) but no data
    return (
      <aside className={`${width} shrink-0 border-r border-[var(--border)] bg-[var(--panel)] p-3`}>
        <div className="text-sm font-semibold text-[var(--text)]">{collapsed ? "S" : "Skept"}</div>
      </aside>
    );
  }

  return (
    <aside
      className={`${width} shrink-0 border-r border-[var(--border)] bg-[var(--panel)] flex flex-col transition-[width] duration-150 ease-out overflow-hidden`}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-3">
        {!collapsed && <div className="text-sm font-semibold text-[var(--text)] truncate">Skept</div>}
        <button
          onClick={() => setCollapsed((v) => !v)}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="text-[var(--muted)] hover:text-[var(--text)] p-1 rounded"
        >
          <Icon name="chevron" />
        </button>
      </div>

      {/* New task */}
      <div className="px-2 pb-2">
        <Link
          href="/chat"
          className={`flex items-center gap-2 rounded-md px-2 py-2 text-sm font-medium bg-[var(--accent)] text-white hover:bg-[var(--accent-hover)] ${collapsed ? "justify-center" : ""}`}
        >
          <Icon name="plus" />
          {!collapsed && <span>New task</span>}
        </Link>
      </div>

      {/* Search */}
      {!collapsed && (
        <div className="px-2 pb-2">
          <div className="relative">
            <span className="absolute left-2 top-1/2 -translate-y-1/2 text-[var(--muted)]">
              <Icon name="search" />
            </span>
            <Input
              id="skept-sidebar-search"
              placeholder="Search…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-8"
            />
          </div>
        </div>
      )}

      <div className="flex-1 overflow-y-auto px-2 space-y-4 pb-4">
        {loadingData && (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        )}
        {error && <ErrorBanner message={error} />}

        {/* Recent */}
        <Section title="Recent" collapsed={collapsed}>
          {!loadingData && filteredConversations.pinned.length === 0 && filteredConversations.rest.length === 0 && (
            <EmptyState title="No conversations" description="Start a new task." />
          )}
          {filteredConversations.pinned.map((c) => (
            <ConvItem
              key={c.id}
              c={c}
              pinned
              collapsed={collapsed}
              isActive={isActive(`/chat`)}
              onTogglePin={() => togglePin(c.id)}
              onOpen={() => router.push(`/chat`)}
            />
          ))}
          {filteredConversations.rest.slice(0, 8).map((c) => (
            <ConvItem
              key={c.id}
              c={c}
              pinned={false}
              collapsed={collapsed}
              isActive={false}
              onTogglePin={() => togglePin(c.id)}
              onOpen={() => router.push(`/chat`)}
            />
          ))}
        </Section>

        {/* Projects */}
        <Section title="Projects" collapsed={collapsed} icon="folder">
          {!loadingData && filteredProjects.length === 0 && <EmptyState title="No projects" />}
          {filteredProjects.slice(0, 8).map((p) => (
            <Link
              key={p.id}
              href="/projects"
              className={`flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--bg)] ${collapsed ? "justify-center" : ""}`}
            >
              <Icon name="folder" />
              {!collapsed && <span className="truncate">{p.name}</span>}
            </Link>
          ))}
        </Section>

        {/* Model explorer */}
        <NavLink href="/models" label="Model explorer" icon="cpu" collapsed={collapsed} active={isActive("/models")} badge={models.length ? String(models.length) : undefined} />

        {/* Usage */}
        <NavLink href="/dashboard" label="Usage" icon="chart" collapsed={collapsed} active={isActive("/dashboard")} />

        {/* Settings */}
        <NavLink href="/settings" label="Settings" icon="settings" collapsed={collapsed} active={isActive("/settings")} />

        {/* Admin */}
        {user.is_admin && (
          <NavLink href="/admin" label="Admin" icon="shield" collapsed={collapsed} active={isActive("/admin")} />
        )}
      </div>

      {/* Bottom: org switcher + account */}
      <div className="border-t border-[var(--border)] p-2 space-y-2">
        {!collapsed && (
          <div className="px-2 py-1.5 text-xs text-[var(--muted)] truncate">
            Org: {user.organization_id ?? "—"}
          </div>
        )}
        <div className={`flex items-center gap-2 px-2 py-1.5 ${collapsed ? "justify-center" : ""}`}>
          <div className="h-7 w-7 rounded-full bg-[var(--accent)] text-white flex items-center justify-center text-xs font-semibold shrink-0">
            {(user.email || "?").charAt(0).toUpperCase()}
          </div>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <div className="text-xs text-[var(--text)] truncate">{user.email}</div>
              <button
                onClick={() => {
                  logout();
                  router.push("/login");
                }}
                className="text-[10px] text-[var(--muted)] hover:text-[var(--text)]"
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}

function Section({
  title,
  collapsed,
  icon,
  children,
}: {
  title: string;
  collapsed: boolean;
  icon?: string;
  children: React.ReactNode;
}) {
  if (collapsed) return <div className="space-y-1">{children}</div>;
  return (
    <div>
      <div className="px-2 py-1 text-[10px] uppercase tracking-wider text-[var(--muted)] font-semibold">
        {title}
      </div>
      <div className="space-y-0.5">{children}</div>
    </div>
  );
}

function NavLink({
  href,
  label,
  icon,
  collapsed,
  active,
  badge,
}: {
  href: string;
  label: string;
  icon: string;
  collapsed: boolean;
  active: boolean;
  badge?: string;
}) {
  return (
    <Link
      href={href}
      className={`flex items-center gap-2 rounded-md px-2 py-1.5 text-sm transition-colors ${
        active
          ? "bg-[var(--accent)]/15 text-[var(--accent)] font-medium"
          : "text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--bg)]"
      } ${collapsed ? "justify-center" : ""}`}
    >
      <Icon name={icon} />
      {!collapsed && (
        <>
          <span className="truncate flex-1">{label}</span>
          {badge && (
            <span className="text-[10px] text-[var(--muted)]">{badge}</span>
          )}
        </>
      )}
    </Link>
  );
}

function ConvItem({
  c,
  pinned,
  collapsed,
  isActive,
  onTogglePin,
  onOpen,
}: {
  c: Conversation;
  pinned: boolean;
  collapsed: boolean;
  isActive: boolean;
  onTogglePin: () => void;
  onOpen: () => void;
}) {
  return (
    <div
      className={`group flex items-center gap-1 rounded-md px-2 py-1.5 text-sm ${
        isActive ? "bg-[var(--accent)]/15 text-[var(--accent)]" : "text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--bg)]"
      }`}
    >
      <button onClick={onOpen} className="flex-1 text-left truncate">
        {collapsed ? <Icon name="chat" /> : c.title || `Conversation ${c.id}`}
      </button>
      {!collapsed && (
        <button
          onClick={onTogglePin}
          aria-label={pinned ? "Unpin" : "Pin"}
          className={`opacity-0 group-hover:opacity-100 ${pinned ? "opacity-100 text-[var(--accent)]" : ""}`}
        >
          <Icon name="pin" />
        </button>
      )}
    </div>
  );
}