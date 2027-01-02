"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Brain, Download, FileText, Info, Package, ScrollText, Share2, Users, X } from "lucide-react";
import { api, downloadArtifact } from "@/lib/api";
import type { MemoryDocument, Project, Workspace } from "@/lib/types";
import type { People } from "@/lib/sharing";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import IconButton from "@/components/ui/IconButton";
import Input from "@/components/ui/Input";
import MemoryTab from "@/components/projects/MemoryTab";
import ProjectFiles from "@/components/projects/ProjectFiles";
import ProjectPeople from "@/components/share/ProjectPeople";
import SharedLinks from "@/components/share/SharedLinks";
import ShareLinkDialog from "@/components/share/ShareLinkDialog";
import type { ShareTarget } from "@/lib/sharing";

export const PROJECT_SECTIONS = [
  { id: "overview", label: "Overview", Icon: Info },
  { id: "instructions", label: "Instructions", Icon: ScrollText },
  { id: "files", label: "Files", Icon: FileText },
  { id: "memory", label: "Memory", Icon: Brain },
  { id: "artifacts", label: "Artifacts", Icon: Package },
  { id: "people", label: "People and links", Icon: Users },
] as const;

export type ProjectSection = (typeof PROJECT_SECTIONS)[number]["id"];

export function isProjectSection(v: string | null | undefined): v is ProjectSection {
  return PROJECT_SECTIONS.some((s) => s.id === v);
}

const FIELD =
  "w-full rounded-xl border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--muted)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-70";

/** Everything about a project that isn't the work itself, in one window behind the three dots. */
export default function ProjectSettings({
  project,
  section,
  onSection,
  onClose,
  onProject,
  onPeople,
  onLeft,
  onPreviewFile,
}: {
  project: Project;
  section: ProjectSection;
  onSection: (s: ProjectSection) => void;
  onClose: () => void;
  onProject: (p: Project) => void;
  onPeople?: (p: People) => void;
  /** The project was deleted, or this person left it. */
  onLeft: () => void;
  onPreviewFile?: (file: { id: number; name: string }) => void;
}) {
  const canEdit = project.role !== "viewer";
  const isOwner = (project.role ?? "owner") === "owner";
  const panelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    return () => before?.focus?.();
  }, []);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      // A window opened on top of this one closes first.
      if (e.key === "Escape" && !e.defaultPrevented && document.querySelectorAll('[role="dialog"]').length === 1) onClose();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);

  return (
    <>
      <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />
      <div className="pointer-events-none fixed inset-0 z-40 flex items-end justify-center sm:items-center sm:p-6">
        <div
          ref={panelRef}
          tabIndex={-1}
          role="dialog"
          aria-modal="true"
          aria-label={`${project.name} settings`}
          className="surface pointer-events-auto flex h-[92dvh] w-full max-w-5xl flex-col overflow-hidden outline-none sm:h-[82vh] sm:flex-row"
        >
          <nav
            aria-label="Project settings"
            className="flex shrink-0 gap-1 overflow-x-auto border-b border-[var(--border)] p-2 sm:w-52 sm:flex-col sm:border-b-0 sm:border-r sm:p-3"
          >
            <div className="hidden truncate px-3 pb-2 pt-1 text-[13px] font-semibold sm:block">{project.name}</div>
            {PROJECT_SECTIONS.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                aria-current={section === id ? "page" : undefined}
                onClick={() => onSection(id)}
                className={`nav-item flex shrink-0 items-center gap-2.5 whitespace-nowrap rounded-xl px-3 py-2 text-left text-[13.5px] font-medium ${
                  section === id ? "text-[var(--text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]"
                }`}
              >
                <Icon size={15} aria-hidden="true" /> {label}
              </button>
            ))}
          </nav>
          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            <div className="flex items-center justify-between px-5 pb-2 pt-4">
              <h2 className="text-lg font-semibold">{PROJECT_SECTIONS.find((s) => s.id === section)!.label}</h2>
              <IconButton label="Close settings" onClick={onClose}>
                <X size={16} />
              </IconButton>
            </div>
            <div className="min-h-0 flex-1 overflow-auto px-5 pb-6 pt-2">
              {section === "overview" ? (
                <Overview project={project} canEdit={canEdit} isOwner={isOwner} onProject={onProject} onLeft={onLeft} />
              ) : section === "instructions" ? (
                <Instructions project={project} canEdit={canEdit} onProject={onProject} />
              ) : section === "files" ? (
                <div className="space-y-4">
                  <ProjectFiles projectId={project.id} readOnly={!canEdit} onPreview={onPreviewFile} />
                  <Workspaces projectId={project.id} canEdit={canEdit} />
                </div>
              ) : section === "memory" ? (
                <Memory projectId={project.id} canEdit={canEdit} isOwner={isOwner} />
              ) : section === "artifacts" ? (
                <Artifacts projectId={project.id} canEdit={canEdit} />
              ) : (
                <div className="space-y-8">
                  <ProjectPeople projectId={project.id} onChanged={onPeople} />
                  <div>
                    <h3 className="mb-2 text-sm font-semibold">Public links</h3>
                    <SharedLinks projectId={project.id} />
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

function useSave(project: Project, onProject: (p: Project) => void) {
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState<string | null>(null);
  const save = async (patch: Partial<Project>) => {
    setState("saving");
    setError(null);
    try {
      onProject(await api.patch<Project>(`/projects/${project.id}`, patch));
      setState("saved");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't save");
      setState("idle");
    }
  };
  const status = error ? (
    <p role="alert" className="text-[13px] text-[var(--danger)]">{error}</p>
  ) : (
    <p role="status" className="text-[13px] text-[var(--muted)]">{state === "saved" ? "Saved" : ""}</p>
  );
  return { save, saving: state === "saving", status, touched: () => setState("idle") };
}

function Overview({
  project,
  canEdit,
  isOwner,
  onProject,
  onLeft,
}: {
  project: Project;
  canEdit: boolean;
  isOwner: boolean;
  onProject: (p: Project) => void;
  onLeft: () => void;
}) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description || "");
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { save, saving, status, touched } = useSave(project, onProject);
  const changed = name.trim() !== project.name || description !== (project.description || "");

  const leave = async () => {
    setConfirming(false);
    try {
      if (isOwner) await api.delete(`/projects/${project.id}`);
      else {
        const me = await api.get<{ id: number }>("/auth/me");
        await api.delete(`/projects/${project.id}/members/${me.id}`);
      }
      onLeft();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
    }
  };

  return (
    <div className="max-w-xl space-y-5">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void save({ name: name.trim(), description });
        }}
      >
        <label className="block space-y-1.5">
          <span className="text-[13px] font-medium text-[var(--text-secondary)]">Name</span>
          <Input value={name} disabled={!canEdit} maxLength={200} onChange={(e) => { setName(e.target.value); touched(); }} />
        </label>
        <label className="block space-y-1.5">
          <span className="text-[13px] font-medium text-[var(--text-secondary)]">Description</span>
          <textarea
            rows={4}
            value={description}
            disabled={!canEdit}
            onChange={(e) => { setDescription(e.target.value); touched(); }}
            className={FIELD}
          />
        </label>
        {canEdit ? (
          <div className="flex items-center gap-3">
            <Button type="submit" disabled={!changed || !name.trim() || saving}>{saving ? "Saving…" : "Save"}</Button>
            {status}
          </div>
        ) : null}
      </form>
      {isOwner ? null : (
        <p className="text-sm text-[var(--text-secondary)]">
          {project.owner_name || "Someone"} shared this project with you. You can {canEdit ? "edit" : "view"} it.
        </p>
      )}
      <div className="flex flex-wrap gap-2 border-t border-[var(--border)] pt-5">
        {isOwner ? (
          <Button variant="secondary" onClick={() => save({ is_archived: !project.is_archived })}>
            {project.is_archived ? "Unarchive project" : "Archive project"}
          </Button>
        ) : null}
        <Button variant="danger" onClick={() => setConfirming(true)}>{isOwner ? "Delete project" : "Leave project"}</Button>
      </div>
      {error ? <p role="alert" className="text-[13px] text-[var(--danger)]">{error}</p> : null}
      <Dialog
        open={confirming}
        onClose={() => setConfirming(false)}
        title={isOwner ? `Delete ${project.name}?` : `Leave ${project.name}?`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button variant="danger" onClick={leave}>{isOwner ? "Delete project" : "Leave project"}</Button>
          </>
        }
      >
        {isOwner
          ? "Collaborators lose access and its public links stop working. Its chats stay in your chat list. This can't be undone."
          : "You lose access to its chats and files, including the chats you started. The owner can invite you again."}
      </Dialog>
    </div>
  );
}

function Instructions({ project, canEdit, onProject }: { project: Project; canEdit: boolean; onProject: (p: Project) => void }) {
  const [text, setText] = useState(project.instructions || "");
  const { save, saving, status, touched } = useSave(project, onProject);
  return (
    <form
      className="flex h-full flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void save({ instructions: text });
      }}
    >
      <p className="text-sm text-[var(--text-secondary)]">How you want this project handled. They go with every task in it.</p>
      <textarea
        aria-label="Instructions"
        placeholder={canEdit ? "For example: write in plain English and keep the brand colours black and white." : "No instructions yet."}
        value={text}
        disabled={!canEdit}
        onChange={(e) => { setText(e.target.value); touched(); }}
        className={`${FIELD} min-h-[220px] flex-1 resize-none leading-relaxed`}
      />
      {canEdit ? (
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={saving || text === (project.instructions || "")}>{saving ? "Saving…" : "Save"}</Button>
          {status}
        </div>
      ) : null}
    </form>
  );
}

function Memory({ projectId, canEdit, isOwner }: { projectId: number; canEdit: boolean; isOwner: boolean }) {
  const [docs, setDocs] = useState<MemoryDocument[]>([]);
  const load = useCallback(async () => {
    try {
      const d = await api.get<MemoryDocument[]>(`/projects/${projectId}/documents`);
      setDocs(Array.isArray(d) ? d : []);
    } catch {
      setDocs([]);
    }
  }, [projectId]);
  useEffect(() => {
    void load();
  }, [load]);
  return <MemoryTab projectId={projectId} documents={docs} onChanged={load} readOnly={!canEdit} showPreview={isOwner} />;
}

function Artifacts({ projectId, canEdit }: { projectId: number; canEdit: boolean }) {
  const [rows, setRows] = useState<{ id: number; name?: string; kind?: string; content_type?: string }[] | null>(null);
  const [sharing, setSharing] = useState<ShareTarget | null>(null);
  useEffect(() => {
    let current = true;
    api
      .get<any[]>(`/artifacts?project_id=${projectId}`)
      .then((r) => current && setRows(Array.isArray(r) ? r : []))
      .catch(() => current && setRows([]));
    return () => {
      current = false;
    };
  }, [projectId]);
  if (rows?.length === 0) return <EmptyState title="No artifacts yet" description="Files that runs in this project produce show up here." />;
  return (
    <>
      <ul className="divide-y divide-[var(--border)]">
        {(rows || []).map((a) => {
          const name = a.name || `Artifact ${a.id}`;
          return (
            <li key={a.id} className="flex items-center gap-2 py-2.5">
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{name}</div>
                <div className="text-[12.5px] text-[var(--muted)]">{a.content_type || a.kind}</div>
              </div>
              {canEdit ? (
                <Button size="sm" variant="secondary" onClick={() => setSharing({ kind: "artifact", artifact_id: a.id, title: name })}>
                  <Share2 size={12} /> Share
                </Button>
              ) : null}
              <Button size="sm" variant="secondary" onClick={() => downloadArtifact(a.id, name)}>
                <Download size={12} /> Download
              </Button>
            </li>
          );
        })}
      </ul>
      {sharing ? <ShareLinkDialog open onClose={() => setSharing(null)} target={sharing} /> : null}
    </>
  );
}

function Workspaces({ projectId, canEdit }: { projectId: number; canEdit: boolean }) {
  const [rows, setRows] = useState<Workspace[]>([]);
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    const r = await api.get<Workspace[]>(`/projects/${projectId}/workspaces`);
    setRows(Array.isArray(r) ? r : []);
  }, [projectId]);
  useEffect(() => {
    load().catch(() => setRows([]));
  }, [load]);
  const act = async (work: () => Promise<unknown>) => {
    setError(null);
    try {
      await work();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
    }
  };
  if (!canEdit && rows.length === 0) return null;
  return (
    <details className="rounded-xl border border-[var(--border)] px-4 py-3">
      <summary className="cursor-pointer text-sm font-medium">Workspaces ({rows.length})</summary>
      {canEdit ? (
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            void act(async () => {
              await api.post(`/projects/${projectId}/workspaces`, { name: name.trim(), path: path || null });
              setName("");
              setPath("");
            });
          }}
        >
          <Input placeholder="Workspace name" value={name} onChange={(e) => setName(e.target.value)} className="min-w-[140px] flex-1" />
          <Input placeholder="Path (optional)" value={path} onChange={(e) => setPath(e.target.value)} className="min-w-[140px] flex-1" />
          <Button type="submit">Add</Button>
        </form>
      ) : null}
      {rows.map((w) => (
        <div key={w.id} className="flex items-center justify-between gap-2 py-2 text-sm">
          <span className="min-w-0 truncate">
            {w.name} {w.path ? <span className="text-[var(--muted)]">({w.path})</span> : null}
          </span>
          {canEdit ? (
            <Button size="sm" variant="ghost" onClick={() => act(() => api.delete(`/projects/${projectId}/workspaces/${w.id}`))}>
              Delete
            </Button>
          ) : null}
        </div>
      ))}
      {error ? <p role="alert" className="text-[13px] text-[var(--danger)]">{error}</p> : null}
    </details>
  );
}
