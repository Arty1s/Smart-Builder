"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { Conversation, Project, User } from "@/lib/types";
import Spinner from "@/components/ui/Spinner";
import Dialog from "@/components/ui/Dialog";
import Button from "@/components/ui/Button";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Logo from "@/components/brand/Logo";
import {
  BarChart3,
  ChevronDown,
  ChevronsUpDown,
  Folder,
  Layers,
  LogOut,
  LucideIcon,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Pin,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  LineChart,
  Mail,
  Trash2,
} from "lucide-react";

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

function initials(user: User | null): string {
  const name = user?.full_name || user?.email || "?";
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.charAt(0).toUpperCase();
}

function displayName(user: User | null): string {
  return user?.full_name || (user?.email ? user.email.split("@")[0] : "User");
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
  // models are fetched on-demand by RoutingSelect via shared cache (FE-010/FE-011)
  const [loadingData, setLoadingData] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [accountOpen, setAccountOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [pendingDelete, setPendingDelete] = useState<Conversation | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [isMac, setIsMac] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const searchParams = useSearchParams();
  const activeConversationId = pathname.startsWith("/chat") ? Number(searchParams?.get("conversationId")) || null : null;

  useEffect(() => {
    setIsMac(typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || ""));
  }, []);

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
        const [convs, projs] = await Promise.all([
          api.get<Conversation[]>("/conversations"),
          api.get<Project[]>("/projects"),
        ]);
        if (cancelled) return;
        setConversations(Array.isArray(convs) ? convs : []);
        setProjects(Array.isArray(projs) ? projs : []);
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
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (collapsed) setCollapsed(false);
        setTimeout(() => searchRef.current?.focus(), 50);
        return;
      }
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) return;
      if (e.key === "/" && !pathname.startsWith("/chat")) {
        e.preventDefault();
        if (collapsed) setCollapsed(false);
        setTimeout(() => searchRef.current?.focus(), 50);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [collapsed, pathname]);

  const togglePin = async (c: Conversation) => {
    try {
      if (pins.has(c.id)) {
        await api.post(`/conversations/${c.id}/unpin`);
      } else {
        await api.post(`/conversations/${c.id}/pin`);
      }
      setPins((prev) => {
        const next = new Set(prev);
        if (next.has(c.id)) next.delete(c.id);
        else next.add(c.id);
        savePins(next);
        return next;
      });
      setConversations((prev) =>
        prev.map((x) => (x.id === c.id ? { ...x, pinned: !pins.has(c.id) } : x))
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed");
    }
  };

  const renameConv = async (c: Conversation, title: string) => {
    const t = title.trim();
    if (!t) return;
    try {
      await api.patch(`/conversations/${c.id}`, { title: t });
      setConversations((prev) => prev.map((x) => (x.id === c.id ? { ...x, title: t } : x)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Rename failed");
    }
  };

  const deleteConv = async (c: Conversation) => {
    try {
      await api.delete(`/conversations/${c.id}`);
      setConversations((prev) => prev.filter((x) => x.id !== c.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Delete failed");
    } finally {
      setPendingDelete(null);
    }
  };

  const filteredConversations = useMemo(() => {
    const q = query.trim().toLowerCase();
    let list = conversations;
    if (q) list = list.filter((c) => (c.title || "").toLowerCase().includes(q));
    const pinned = list.filter((c) => pins.has(c.id) || c.pinned);
    const rest = list.filter((c) => !(pins.has(c.id) || c.pinned));
    return { pinned, rest };
  }, [conversations, query, pins]);

  const isActive = (href: string) => pathname === href || pathname.startsWith(href + "/");

  const hide =
    pathname === "/" ||
    pathname.startsWith("/pricing") ||
    pathname.startsWith("/faq") ||
    pathname.startsWith("/login");

  if (hide) return null;

  if (authLoading || !user) {
    return <aside className="h-full w-[68px] min-w-[68px] shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)]" />;
  }

  const width = collapsed ? "w-[68px] min-w-[68px]" : "w-[272px] min-w-[272px]";

  const navItem = (
    href: string,
    label: string,
    IconComp: LucideIcon,
    opts?: { active?: boolean; badge?: React.ReactNode }
  ) => {
    const active = opts?.active ?? isActive(href);
    return (
      <Link
        href={href}
        title={collapsed ? label : undefined}
        aria-current={active ? "page" : undefined}
        className={`group relative flex items-center gap-3 rounded-[10px] px-3 py-2 text-[14px] font-medium transition-colors ${
          collapsed ? "justify-center" : ""
        } ${
          active
            ? "bg-[var(--hover)] text-[var(--text)]"
            : "text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)]"
        }`}
      >
        {active && !collapsed && (
          <span className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-r-full bg-[var(--accent)]" aria-hidden="true" />
        )}
        <IconComp size={18} className={active ? "text-[var(--accent-text)]" : ""} />
        {!collapsed && <span className="flex-1 truncate">{label}</span>}
        {!collapsed && opts?.badge}
      </Link>
    );
  };

  const recent = [...filteredConversations.pinned, ...filteredConversations.rest];
  const visibleRecent = showAll ? recent.slice(0, 50) : recent.slice(0, 8);

  return (
    <aside
      className={`${width} h-full shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)] flex flex-col transition-[width] duration-200 ease-out overflow-hidden`}
    >
      {/* Header */}
      <div className={`flex items-center px-3 pt-4 pb-3 ${collapsed ? "justify-center" : "justify-between"}`}>
        {!collapsed && (
          <Link href="/chat" className="flex min-w-0 items-center rounded-lg pl-1" aria-label="Skept home">
            <Logo size={32} />
          </Link>
        )}
        <button
          onClick={() => setCollapsed((v) => !v)}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand" : "Collapse"}
          className="rounded-lg p-1.5 text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
        >
          {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
        </button>
      </div>

      {/* Primary action */}
      <div className="px-3 pb-3">
        <Link
          href="/chat"
          title={collapsed ? "New chat" : undefined}
          className={`flex items-center gap-2.5 rounded-[10px] bg-[var(--accent)] text-[14px] font-semibold text-white shadow-[0_1px_0_rgba(255,255,255,0.15)_inset,0_8px_20px_-8px_var(--accent-ring)] hover:bg-[var(--accent-hover)] ${
            collapsed ? "h-10 w-10 justify-center" : "px-3.5 py-2.5"
          }`}
        >
          <Plus size={18} />
          {!collapsed && <span>New chat</span>}
        </Link>
      </div>

      {/* Nav */}
      <nav className="space-y-0.5 px-3" aria-label="Main">
        <button
          type="button"
          onClick={() => {
            if (collapsed) setCollapsed(false);
            setTimeout(() => searchRef.current?.focus(), 50);
          }}
          title={collapsed ? "Search" : undefined}
          className={`flex w-full items-center gap-3 rounded-[10px] px-3 py-2 text-[14px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--hover)] hover:text-[var(--text)] ${
            collapsed ? "justify-center" : ""
          }`}
        >
          <Search size={18} />
          {!collapsed && (
            <>
              <span className="flex-1 text-left">Search</span>
              <span className="kbd">{isMac ? "⌘" : "Ctrl"} K</span>
            </>
          )}
        </button>
        {navItem("/projects", "Projects", Folder)}
        {navItem("/models", "Explore models", Layers)}
        {navItem("/dashboard", "Usage", BarChart3)}
        {user.is_admin ? navItem("/admin/analytics", "Analytics", LineChart) : null}
        {user.is_admin ? navItem("/admin/messages", "Messages", Mail) : null}
        {user.is_admin ? navItem("/admin", "Admin", ShieldCheck, { active: pathname === "/admin" }) : null}
      </nav>

      <div className="mx-4 my-3 h-px bg-[var(--border)]" />

      {/* Search input */}
      {!collapsed && (
        <div className="px-3 pb-2">
          <label htmlFor="skept-sidebar-search" className="sr-only">Search conversations</label>
          <div className="relative">
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted)]">
              <Search size={14} />
            </span>
            <input
              ref={searchRef}
              id="skept-sidebar-search"
              placeholder="Filter conversations"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setQuery("");
                  (e.target as HTMLInputElement).blur();
                }
              }}
              className="w-full rounded-[10px] border border-[var(--border)] bg-[var(--panel)] px-3 py-2 pl-9 text-[13px] text-[var(--text)] placeholder:text-[var(--muted)] focus:border-[var(--accent)] focus:outline-none focus:ring-4 focus:ring-[var(--accent-subtle)]"
            />
          </div>
        </div>
      )}

      {/* Recent */}
      <div className="flex-1 space-y-3 overflow-y-auto px-3 pb-4">
        {loadingData && (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        )}
        {error && <ErrorBanner message={error} />}

        {!collapsed && (
          <div>
            <div className="eyebrow px-2 pb-1.5 pt-1">Recent</div>
            {!loadingData && recent.length === 0 && (
              <div className="px-2 py-3 text-[13px] text-[var(--muted)]">
                {query ? "No matches" : "No conversations yet"}
              </div>
            )}
            <div className="space-y-0.5">
              {visibleRecent.map((c) => (
                <ConvItem
                  key={c.id}
                  c={c}
                  active={activeConversationId === c.id}
                  pinned={pins.has(c.id) || !!c.pinned}
                  collapsed={collapsed}
                  editing={editingId === c.id}
                  editTitle={editTitle}
                  onEditTitle={setEditTitle}
                  onStartEdit={() => {
                    setEditingId(c.id);
                    setEditTitle(c.title || "");
                  }}
                  onSaveEdit={() => {
                    renameConv(c, editTitle);
                    setEditingId(null);
                  }}
                  onCancelEdit={() => setEditingId(null)}
                  onTogglePin={() => togglePin(c)}
                  onOpen={() => router.push(`/chat?conversationId=${c.id}`)}
                  onDelete={() => setPendingDelete(c)}
                />
              ))}
            </div>
            {recent.length > 8 && (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="mt-1 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-[13px] text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
              >
                <ChevronDown size={14} className={showAll ? "rotate-180 transition-transform" : "transition-transform"} />
                {showAll ? "Show less" : `Show ${recent.length - 8} more`}
              </button>
            )}
          </div>
        )}
      </div>

      {/* Bottom */}
      <div className="space-y-1 border-t border-[var(--border)] p-3">
        {navItem("/settings", "Settings", Settings)}
        <div className="relative">
          <button
            type="button"
            onClick={() => setAccountOpen((v) => !v)}
            aria-expanded={accountOpen}
            aria-haspopup="menu"
            className={`flex w-full items-center gap-2.5 rounded-xl border border-[var(--border)] bg-[var(--panel)] px-2.5 py-2 transition-colors hover:border-[var(--border-strong)] ${
              collapsed ? "justify-center border-transparent bg-transparent px-0" : ""
            }`}
            title={collapsed ? displayName(user) : undefined}
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[var(--accent)] to-[#6b8cff] text-xs font-semibold text-white">
              {initials(user)}
            </div>
            {!collapsed && (
              <>
                <div className="min-w-0 flex-1 text-left">
                  <div className="truncate text-[13px] font-semibold text-[var(--text)]">{displayName(user)}</div>
                  <div className="truncate text-[11px] text-[var(--muted)]">Personal workspace</div>
                </div>
                <ChevronsUpDown size={14} className="text-[var(--muted)]" />
              </>
            )}
          </button>
          {accountOpen && !collapsed && (
            <div role="menu" className="absolute bottom-full left-0 right-0 mb-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] p-1 shadow-[var(--shadow-lg)] animate-fade-up">
              <div className="px-3 py-2 text-[12px] text-[var(--muted)] truncate">{user.email}</div>
              <Link
                href="/settings"
                role="menuitem"
                className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
                onClick={() => setAccountOpen(false)}
              >
                <Settings size={14} /> Settings
              </Link>
              <button
                type="button"
                role="menuitem"
                className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
                onClick={() => {
                  setAccountOpen(false);
                  logout();
                  router.push("/login");
                }}
              >
                <LogOut size={14} /> Sign out
              </button>
            </div>
          )}
        </div>
      </div>
      <Dialog
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete conversation?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => pendingDelete && deleteConv(pendingDelete)}
            >
              Delete
            </Button>
          </>
        }
      >
        {pendingDelete ? (
          <p>
            Delete “{pendingDelete.title || `Conversation ${pendingDelete.id}`}”? This cannot
            be undone.
          </p>
        ) : null}
      </Dialog>
    </aside>
  );
}

function ConvItem({
  c,
  active,
  pinned,
  collapsed,
  editing,
  editTitle,
  onEditTitle,
  onStartEdit,
  onSaveEdit,
  onCancelEdit,
  onTogglePin,
  onOpen,
  onDelete,
}: {
  c: Conversation;
  active?: boolean;
  pinned: boolean;
  collapsed: boolean;
  editing: boolean;
  editTitle: string;
  onEditTitle: (v: string) => void;
  onStartEdit: () => void;
  onSaveEdit: () => void;
  onCancelEdit: () => void;
  onTogglePin: () => void;
  onOpen: () => void;
  onDelete: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  if (collapsed) {
    return (
      <button
        onClick={onOpen}
        title={c.title || `Conversation ${c.id}`}
        className="w-full flex justify-center py-2 text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)] rounded-lg"
      >
        <MessageSquare size={16} />
      </button>
    );
  }
  return (
    <div className={`group flex items-center gap-2 rounded-lg px-2 py-1.5 text-[13.5px] hover:bg-[var(--hover)] ${active ? "bg-[var(--hover)]" : ""}`}>
      {pinned ? (
        <Pin size={12} className="shrink-0 fill-[var(--accent)] text-[var(--accent)]" aria-label="Pinned" />
      ) : (
        <MessageSquare size={14} className="shrink-0 text-[var(--muted)]" />
      )}
      {editing ? (
        <input
          autoFocus
          value={editTitle}
          onChange={(e) => onEditTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") onSaveEdit();
            if (e.key === "Escape") onCancelEdit();
          }}
          onBlur={onSaveEdit}
          className="flex-1 bg-transparent border border-[var(--border)] rounded px-1 text-sm text-[var(--text)]"
        />
      ) : (
        <button onClick={onOpen} className={`min-w-0 flex-1 truncate text-left hover:text-[var(--text)] ${active ? "text-[var(--text)]" : "text-[var(--text-secondary)]"}`}>
          {c.title || `Conversation ${c.id}`}
        </button>
      )}
      <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100">
        <button onClick={onTogglePin} aria-label={pinned ? "Unpin" : "Pin"} title={pinned ? "Unpin" : "Pin"} className="p-1 text-[var(--muted)] hover:text-[var(--accent)]">
          <Pin size={12} className={pinned ? "fill-[var(--accent)] text-[var(--accent)]" : ""} />
        </button>
        <button onClick={onStartEdit} aria-label="Rename" title="Rename" className="p-1 text-[var(--muted)] hover:text-[var(--text)]">
          <Pencil size={12} />
        </button>
        <button onClick={onDelete} aria-label="Delete" title="Delete" className="p-1 text-[var(--muted)] hover:text-red-400">
          <Trash2 size={12} />
        </button>
      </div>
    </div>
  );
}