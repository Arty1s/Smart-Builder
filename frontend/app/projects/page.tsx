"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Select from "@/components/ui/Select";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import Mascot from "@/components/chat/Mascot";
import Spinner from "@/components/ui/Spinner";
import ErrorBanner from "@/components/ui/ErrorBanner";
import type { Conversation, Project } from "@/lib/types";
import {
  PROJECT_TYPES,
  PROJECT_ICONS,
  projectType,
  isFavorite,
  isArchived,
  setLocalFlag,
} from "@/lib/projects";
import ProjectCard from "@/components/projects/ProjectCard";
import ProjectTypeChip from "@/components/projects/ProjectTypeChip";
import { IconForName } from "@/components/projects/ProjectIcon";
import {
  FolderPlus,
  Search,
  LayoutGrid,
  List,
  Plus,
  X,
} from "lucide-react";

const VIEW_KEY = "skept:projects:view";

type EditState = { project: Project; mode: "rename" | "description" } | null;

export default function ProjectsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();

  const [projects, setProjects] = useState<Project[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loadingData, setLoadingData] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("All");
  const [statusFilter, setStatusFilter] = useState("All");
  const [sort, setSort] = useState("Recently updated");
  const [view, setView] = useState<"grid" | "list">("grid");

  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [cName, setCName] = useState("");
  const [cDesc, setCDesc] = useState("");
  const [cType, setCType] = useState("Automatic");
  const [cIcon, setCIcon] = useState("Folder");
  const [cInstr, setCInstr] = useState("");

  const [edit, setEdit] = useState<EditState>(null);
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const [confirmDelete, setConfirmDelete] = useState<Project | null>(null);

  useEffect(() => {
    try {
      const v = localStorage.getItem(VIEW_KEY);
      if (v === "list" || v === "grid") setView(v);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(VIEW_KEY, view);
    } catch {
      // ignore
    }
  }, [view]);

  const load = async () => {
    setLoadingData(true);
    setError(null);
    try {
      const [ps, cs] = await Promise.all([
        api.get<Project[]>("/projects"),
        api.get<Conversation[]>("/conversations"),
      ]);
      setProjects(Array.isArray(ps) ? ps : []);
      setConversations(Array.isArray(cs) ? cs : []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load projects");
    } finally {
      setLoadingData(false);
    }
  };

  useEffect(() => {
    if (user) load();
  }, [user]);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  // keyboard: "/" focuses search
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if (e.key === "/") {
        e.preventDefault();
        const el = document.getElementById("projects-search");
        if (el) (el as HTMLInputElement).focus();
      }
      if (e.key === "Escape") {
        setCreateOpen(false);
        setEdit(null);
        setConfirmDelete(null);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const convsByProject = useMemo(() => {
    const map = new Map<number, Conversation[]>();
    for (const c of conversations) {
      if (c.project_id != null) {
        const arr = map.get(c.project_id) || [];
        arr.push(c);
        map.set(c.project_id, arr);
      }
    }
    return map;
  }, [conversations]);

  const excerptFor = (p: Project): string | null => {
    const cs = convsByProject.get(p.id);
    if (cs && cs.length) {
      const latest = [...cs].sort((a, b) => (b.id || 0) - (a.id || 0))[0];
      if (latest?.title) return latest.title;
    }
    return null;
  };

  const filtered = useMemo(() => {
    let list = [...projects];
    const q = query.trim().toLowerCase();
    if (q) {
      list = list.filter(
        (p) =>
          (p.name || "").toLowerCase().includes(q) ||
          (p.description || "").toLowerCase().includes(q)
      );
    }
    if (typeFilter !== "All") {
      list = list.filter((p) => projectType(p) === typeFilter);
    }
    if (statusFilter === "Favorites") {
      list = list.filter((p) => isFavorite(p));
    } else if (statusFilter === "Active") {
      list = list.filter((p) => !isArchived(p));
    } else if (statusFilter === "Archived") {
      list = list.filter((p) => isArchived(p));
    }
    list.sort((a, b) => {
      if (sort === "Alphabetical") return (a.name || "").localeCompare(b.name || "");
      if (sort === "Oldest first") {
        return new Date(a.created_at || 0).getTime() - new Date(b.created_at || 0).getTime();
      }
      if (sort === "Recently created") {
        return new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime();
      }
      // Recently updated
      return new Date(b.updated_at || b.created_at || 0).getTime() - new Date(a.updated_at || a.created_at || 0).getTime();
    });
    return list;
  }, [projects, query, typeFilter, statusFilter, sort]);

  const patchProject = async (id: number, patch: Partial<Project>) => {
    setError(null);
    let snapshot: Project | undefined;
    // optimistic
    setProjects((prev) => {
      snapshot = prev.find((p) => p.id === id);
      return prev.map((p) => (p.id === id ? { ...p, ...patch } : p));
    });
    try {
      const updated = await api.patch<Project>(`/projects/${id}`, patch);
      setProjects((prev) => prev.map((p) => (p.id === id ? { ...p, ...updated } : p)));
      // local flags fallback
      if (typeof patch.is_favorite === "boolean") setLocalFlag(id, "fav", patch.is_favorite);
      if (typeof patch.is_archived === "boolean") setLocalFlag(id, "arch", patch.is_archived);
    } catch (e) {
      // rollback using previous snapshot
      setProjects((prev) => prev.map((p) => (p.id === id ? (snapshot || p) : p)));
      setError(e instanceof Error ? e.message : "Failed to update project");
    }
  };

  const handleToggleFavorite = (p: Project) => {
    patchProject(p.id, { is_favorite: !isFavorite(p) });
  };

  const handleToggleArchive = (p: Project) => {
    patchProject(p.id, { is_archived: !isArchived(p) });
  };

  const handleRename = (p: Project) => {
    setEdit({ project: p, mode: "rename" });
    setEditName(p.name || "");
    setEditDesc(p.description || "");
  };

  const handleEditDescription = (p: Project) => {
    setEdit({ project: p, mode: "description" });
    setEditName(p.name || "");
    setEditDesc(p.description || "");
  };

  const handleDuplicate = async (p: Project) => {
    setError(null);
    try {
      let created: Project | null = null;
      try {
        created = await api.post<Project>(`/projects/${p.id}/duplicate`);
      } catch {
        // fallback: create copy
        created = await api.post<Project>("/projects", {
          name: `${p.name} (copy)`,
          description: p.description,
          instructions: p.instructions,
          type: projectType(p),
          icon: p.icon,
        });
      }
      if (created) {
        setProjects((prev) => [created as Project, ...prev]);
      } else {
        load();
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to duplicate project");
    }
  };

  const handleDelete = (p: Project) => {
    setConfirmDelete(p);
  };

  const confirmDeleteNow = async () => {
    if (!confirmDelete) return;
    const p = confirmDelete;
    setConfirmDelete(null);
    setError(null);
    const prev = projects;
    setProjects((cur) => cur.filter((x) => x.id !== p.id));
    try {
      await api.delete(`/projects/${p.id}`);
    } catch (e) {
      setProjects(prev);
      setError(e instanceof Error ? e.message : "Failed to delete project");
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cName.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const created = await api.post<Project>("/projects", {
        name: cName.trim(),
        description: cDesc.trim() || null,
        instructions: cInstr.trim() || null,
        type: cType,
        icon: cIcon,
      });
      setCreateOpen(false);
      setCName("");
      setCDesc("");
      setCType("Automatic");
      setCIcon("Folder");
      setCInstr("");
      router.push(`/projects/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    } finally {
      setCreating(false);
    }
  };

  const handleSaveEdit = async () => {
    if (!edit) return;
    setSavingEdit(true);
    setError(null);
    try {
      const patch: any = { name: editName.trim() || edit.project.name, description: editDesc };
      await patchProject(edit.project.id, patch);
      setEdit(null);
    } finally {
      setSavingEdit(false);
    }
  };

  if (loading) return <p className="p-6">Loading...</p>;
  if (!user) return null;

  const isEmpty = !loadingData && projects.length === 0;

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--text)]">Projects</h1>
          <p className="text-sm text-[var(--muted)] mt-1">
            Organize your work, keep context, and pick up where you left off.
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus size={16} /> New project
        </Button>
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      {/* Empty state */}
      {isEmpty ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <div className="mb-4 opacity-80"><Mascot size={80} alt="" /></div>
          <h2 className="text-lg font-semibold text-[var(--text)]">Your ideas deserve their own space.</h2>
          <p className="text-sm text-[var(--muted)] mt-2 max-w-md">
            Create a project to keep your conversations, files, instructions and work together.
          </p>
          <Button className="mt-6" onClick={() => setCreateOpen(true)}>
            Create your first project
          </Button>
        </div>
      ) : (
        <>
          {/* Toolbar */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[200px] max-w-md">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted)]" />
              <input
                id="projects-search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search projects..."
                className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-md pl-9 pr-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
              />
            </div>
            <Select
              options={[{ value: "All", label: "All types" }, ...PROJECT_TYPES.filter((t) => t !== "Automatic").map((t) => ({ value: t, label: t }))]}
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            />
            <Select
              options={[
                { value: "All", label: "All" },
                { value: "Favorites", label: "Favorites" },
                { value: "Active", label: "Active" },
                { value: "Archived", label: "Archived" },
              ]}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            />
            <Select
              options={[
                { value: "Recently updated", label: "Recently updated" },
                { value: "Recently created", label: "Recently created" },
                { value: "Alphabetical", label: "Alphabetical" },
                { value: "Oldest first", label: "Oldest first" },
              ]}
              value={sort}
              onChange={(e) => setSort(e.target.value)}
            />
            <div className="flex items-center border border-[var(--border)] rounded-md overflow-hidden">
              <button
                type="button"
                onClick={() => setView("grid")}
                aria-label="Gallery view"
                className={`p-2 ${view === "grid" ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--muted)]"}`}
              >
                <LayoutGrid size={16} />
              </button>
              <button
                type="button"
                onClick={() => setView("list")}
                aria-label="List view"
                className={`p-2 ${view === "list" ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--muted)]"}`}
              >
                <List size={16} />
              </button>
            </div>
          </div>

          {loadingData ? (
            <div className="flex justify-center py-12">
              <Spinner />
            </div>
          ) : filtered.length === 0 ? (
            <EmptyState title="No projects match" description="Try adjusting your filters." />
          ) : (
            <div
              className={
                view === "grid"
                  ? "grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-5"
                  : "flex flex-col gap-2"
              }
            >
              {filtered.map((p) => (
                <ProjectCard
                  key={p.id}
                  project={p}
                  excerpt={excerptFor(p)}
                  view={view}
                  onToggleFavorite={handleToggleFavorite}
                  onToggleArchive={handleToggleArchive}
                  onRename={handleRename}
                  onEditDescription={handleEditDescription}
                  onDuplicate={handleDuplicate}
                  onDelete={handleDelete}
                />
              ))}
              {/* dashed create card */}
              <button
                type="button"
                onClick={() => setCreateOpen(true)}
                className="flex flex-col items-center justify-center gap-2 p-6 rounded-[10px] border-2 border-dashed border-[var(--border)] text-[var(--muted)] hover:text-[var(--text)] hover:border-[var(--accent)] transition-colors min-h-[140px]"
              >
                <FolderPlus size={24} />
                <span className="text-sm font-medium">Create a new project</span>
              </button>
            </div>
          )}
        </>
      )}

      {/* Create modal */}
      {createOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setCreateOpen(false)}
        >
          <div
            className="w-full max-w-lg rounded-[10px] border border-[var(--border)] bg-[var(--panel)] p-5 text-[var(--text)] shadow-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold">New project</h2>
              <button onClick={() => setCreateOpen(false)} className="text-[var(--muted)] hover:text-[var(--text)]">
                <X size={16} />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-3">
              <div>
                <label className="text-xs text-[var(--muted)]">Name *</label>
                <Input value={cName} onChange={(e) => setCName(e.target.value)} required autoFocus />
              </div>
              <div>
                <label className="text-xs text-[var(--muted)]">Description</label>
                <Input value={cDesc} onChange={(e) => setCDesc(e.target.value)} />
              </div>
              <div>
                <label className="text-xs text-[var(--muted)]">Type</label>
                <Select
                  options={PROJECT_TYPES.map((t) => ({ value: t, label: t }))}
                  value={cType}
                  onChange={(e) => setCType(e.target.value)}
                />
              </div>
              <div>
                <label className="text-xs text-[var(--muted)]">Icon</label>
                <div className="flex flex-wrap gap-2">
                  {PROJECT_ICONS.map((ic) => {
                    const Cmp = IconForName(ic);
                    return (
                      <button
                        key={ic}
                        type="button"
                        onClick={() => setCIcon(ic)}
                        className={`p-2 rounded-md border ${cIcon === ic ? "border-[var(--accent)] text-[var(--accent)]" : "border-[var(--border)] text-[var(--muted)]"}`}
                      >
                        <Cmp size={16} />
                      </button>
                    );
                  })}
                </div>
              </div>
              <div>
                <label className="text-xs text-[var(--muted)]">Instructions</label>
                <textarea
                  value={cInstr}
                  onChange={(e) => setCInstr(e.target.value)}
                  rows={3}
                  className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" onClick={() => setCreateOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={creating || !cName.trim()}>
                  {creating ? "Creating..." : "Create"}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit modal */}
      {edit && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setEdit(null)}
        >
          <div
            className="w-full max-w-lg rounded-[10px] border border-[var(--border)] bg-[var(--panel)] p-5 text-[var(--text)] shadow-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="text-sm font-semibold mb-3">
              {edit.mode === "rename" ? "Rename project" : "Edit description"}
            </h2>
            <div className="space-y-3">
              <div>
                <label className="text-xs text-[var(--muted)]">Name</label>
                <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
              </div>
              <div>
                <label className="text-xs text-[var(--muted)]">Description</label>
                <Input value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
              </div>
            </div>
            <div className="flex justify-end gap-2 mt-4">
              <Button variant="secondary" onClick={() => setEdit(null)}>
                Cancel
              </Button>
              <Button onClick={handleSaveEdit} disabled={savingEdit}>
                {savingEdit ? "Saving..." : "Save"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Delete confirm */}
      {confirmDelete && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setConfirmDelete(null)}
        >
          <div
            className="w-full max-w-md rounded-[10px] border border-[var(--border)] bg-[var(--panel)] p-5 text-[var(--text)] shadow-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="text-sm font-semibold mb-2">Delete project?</h2>
            <p className="text-sm text-[var(--muted)]">
              Delete “{confirmDelete.name}”? This cannot be undone.
            </p>
            <div className="flex justify-end gap-2 mt-4">
              <Button variant="secondary" onClick={() => setConfirmDelete(null)}>
                Cancel
              </Button>
              <Button variant="danger" onClick={confirmDeleteNow}>
                Delete
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}