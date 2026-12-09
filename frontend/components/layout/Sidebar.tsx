"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { Conversation, Project, User } from "@/lib/types";
import Spinner from "@/components/ui/Spinner";
import Dialog from "@/components/ui/Dialog";
import Button from "@/components/ui/Button";
import Mascot from "@/components/chat/Mascot";
import ErrorBanner from "@/components/ui/ErrorBanner";
import {
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Folder,
  LogOut,
  MessageSquarePlus,
  LucideIcon,
  MoreHorizontal,
  Pencil,
  Pin,
  Search,
  Settings,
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
  const searchRef = useRef<HTMLInputElement | null>(null);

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
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) return;
      if (e.key === "/") {
        e.preventDefault();
        if (collapsed) setCollapsed(false);
        setTimeout(() => searchRef.current?.focus(), 50);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [collapsed]);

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

  if (authLoading) {
    return <aside className="w-16 min-w-16 shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)]" />;
  }

  if (!user) {
    return (
      <aside className="w-16 min-w-16 shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)] p-3">
        <div className="text-sm font-semibold text-[var(--text)]">S</div>
      </aside>
    );
  }

  const width = collapsed ? "w-16 min-w-16" : "w-[272px] min-w-[272px]";

  const navItem = (
    href: string,
    label: string,
    IconComp: any,
    opts?: { active?: boolean; subtle?: boolean }
  ) => {
    const active = opts?.active ?? isActive(href);
    return (
      <Link
        href={href}
        title={collapsed ? label : undefined}
        className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors ${
          collapsed ? "justify-center" : ""
        } ${
          opts?.subtle
            ? "bg-[var(--accent-subtle)] text-[var(--accent)]"
            : active
            ? "bg-[var(--hover)] text-[var(--text)]"
            : "text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)]"
        }`}
      >
        <IconComp size={18} />
        {!collapsed && <span className="truncate">{label}</span>}
      </Link>
    );
  };

  return (
    <aside
      className={`${width} shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)] flex flex-col transition-[width] duration-200 ease-out overflow-hidden`}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-3">
        {!collapsed && (
          <div className="flex items-center gap-2 min-w-0">
            <Mascot size={24} alt="" />
            <span className="text-sm font-semibold text-[var(--text)] truncate">Skept</span>
          </div>
        )}
        <button
          onClick={() => setCollapsed((v) => !v)}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          title={collapsed ? "Expand" : "Collapse"}
          className="text-[var(--muted)] hover:text-[var(--text)] p-1.5 rounded-lg hover:bg-[var(--hover)]"
        >
          {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
        </button>
      </div>

      {/* Nav */}
      <nav className="px-2 space-y-1">
        {navItem("/chat", "New chat", MessageSquarePlus, { subtle: true })}
        <button
          type="button"
          onClick={() => {
            if (collapsed) setCollapsed(false);
            setTimeout(() => searchRef.current?.focus(), 50);
          }}
          title={collapsed ? "Search" : undefined}
          className={`w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)] transition-colors ${
            collapsed ? "justify-center" : ""
          }`}
        >
          <Search size={18} />
          {!collapsed && <span>Search</span>}
        </button>
        {navItem("/projects", "Projects", Folder)}
        {navItem("/models", "Models", Cpu)}
        {navItem("/dashboard", "Usage", BarChart3)}
      </nav>

      <div className="mx-3 my-3 h-px bg-[var(--border)]" />

      {/* Search input */}
      {!collapsed && (
        <div className="px-2 pb-2">
          <div className="relative">
            <span className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted)]">
              <Search size={14} />
            </span>
            <input
              ref={searchRef}
              id="skept-sidebar-search"
              placeholder="Search conversations..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 pl-9 text-sm text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
            />
          </div>
        </div>
      )}

      {/* Recent */}
      <div className="flex-1 overflow-y-auto px-2 space-y-3 pb-4">
        {loadingData && (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        )}
        {error && <ErrorBanner message={error} />}

        {!collapsed && (
          <div>
            <div className="px-2 py-1 text-[11px] uppercase tracking-wider text-[var(--muted)] font-semibold">
              Recent
            </div>
            {!loadingData &&
              filteredConversations.pinned.length === 0 &&
              filteredConversations.rest.length === 0 && (
                <div className="px-2 py-3 text-sm text-[var(--muted)]">No conversations yet</div>
              )}
            <div className="space-y-0.5">
              {[...filteredConversations.pinned, ...filteredConversations.rest].slice(0, 30).map((c) => (
                <ConvItem
                  key={c.id}
                  c={c}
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
          </div>
        )}
      </div>

      {/* Bottom */}
      <div className="border-t border-[var(--border)] p-2 space-y-1">
        {navItem("/settings", "Settings", Settings)}
        <div className="relative">
          <button
            type="button"
            onClick={() => setAccountOpen((v) => !v)}
            className={`w-full flex items-center gap-2 rounded-xl px-2 py-2 hover:bg-[var(--hover)] transition-colors ${
              collapsed ? "justify-center" : ""
            }`}
            title={collapsed ? displayName(user) : undefined}
          >
            <div className="h-8 w-8 rounded-full bg-[var(--accent)] text-white flex items-center justify-center text-xs font-semibold shrink-0">
              {initials(user)}
            </div>
            {!collapsed && (
              <>
                <div className="min-w-0 flex-1 text-left">
                  <div className="text-sm font-medium text-[var(--text)] truncate">
                    {displayName(user)}
                  </div>
                  <div className="text-[11px] text-[var(--muted)] truncate">Skept Workspace</div>
                </div>
                <ChevronRight size={14} className="text-[var(--muted)]" />
              </>
            )}
          </button>
          {accountOpen && !collapsed && (
            <div className="absolute bottom-full left-0 right-0 mb-2 rounded-xl border border-[var(--border)] bg-[var(--panel)] shadow-lg p-1">
              <Link
                href="/settings"
                className="flex items-center gap-2 px-3 py-2 text-sm text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)] rounded-lg"
                onClick={() => setAccountOpen(false)}
              >
                <Settings size={14} /> Settings
              </Link>
              <button
                type="button"
                className="w-full flex items-center gap-2 px-3 py-2 text-sm text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)] rounded-lg"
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
        <MessageSquarePlus size={16} />
      </button>
    );
  }
  return (
    <div className="group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm hover:bg-[var(--hover)]">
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
        <button onClick={onOpen} className="flex-1 text-left truncate text-[var(--text-secondary)] hover:text-[var(--text)]">
          {c.title || `Conversation ${c.id}`}
        </button>
      )}
      <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100">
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