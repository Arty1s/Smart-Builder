"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api, downloadArtifact } from "@/lib/api";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import Input from "@/components/ui/Input";
import Card from "@/components/ui/Card";
import EmptyState from "@/components/ui/EmptyState";
import Tabs from "@/components/ui/Tabs";
import Spinner from "@/components/ui/Spinner";
import ErrorBanner from "@/components/ui/ErrorBanner";
import ProjectTypeChip from "@/components/projects/ProjectTypeChip";
import { PROJECT_TONE } from "@/components/projects/ProjectCard";
import { TypeIcon } from "@/components/projects/ProjectIcon";
import ProjectChat from "@/components/projects/ProjectChat";
import type { Conversation, MemoryDocument, Project, Workspace } from "@/lib/types";
import MemoryTab from "@/components/projects/MemoryTab";
import ProjectFiles from "@/components/projects/ProjectFiles";
import { projectType, fetchProjectThumbnail, fetchArtifactBlob, isFavorite, isArchived, setLocalFlag, relativeTime, isImageContentType } from "@/lib/projects";
import {
  Star,
  Settings,
  Plus,
  Trash2,
  Download,
  RefreshCw,
  Monitor,
  Tablet,
  Smartphone,
  ExternalLink,
  Pencil,
} from "lucide-react";

export default function ProjectWorkspacePage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const params = useParams();
  const id = Number(params?.id);

  const [project, setProject] = useState<Project | null>(null);
  const [loadingProject, setLoadingProject] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tab, setTab] = useState("overview");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [memoryDocs, setMemoryDocs] = useState<MemoryDocument[]>([]);
  const [artifacts, setArtifacts] = useState<any[]>([]);

  const [selectedConvId, setSelectedConvId] = useState<number | null>(null);

  const [editingInstr, setEditingInstr] = useState(false);
  const [instrDraft, setInstrDraft] = useState("");
  const [savingInstr, setSavingInstr] = useState(false);

  const [wsName, setWsName] = useState("");
  const [wsPath, setWsPath] = useState("");
  const [pendingDeleteWs, setPendingDeleteWs] = useState<number | null>(null);
  const [pendingDeleteConv, setPendingDeleteConv] = useState<number | null>(null);

  const [previewArtifactId, setPreviewArtifactId] = useState<number | null>(null);
  const [previewChecked, setPreviewChecked] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [viewport, setViewport] = useState<"desktop" | "tablet" | "mobile">("desktop");

  const [thumbUrl, setThumbUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const loadProject = async () => {
    if (!Number.isFinite(id)) return;
    setLoadingProject(true);
    setError(null);
    try {
      const p = await api.get<Project>(`/projects/${id}`);
      setProject(p);
      setInstrDraft(p.instructions || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load project");
    } finally {
      setLoadingProject(false);
    }
  };

  const loadMemory = async () => {
    if (!Number.isFinite(id)) return;
    try {
      const docs = await api.get<MemoryDocument[]>(`/projects/${id}/documents`);
      setMemoryDocs(Array.isArray(docs) ? docs : []);
    } catch {
      setMemoryDocs([]);
    }
  };

  const loadDetail = async () => {
    if (!Number.isFinite(id)) return;
    try {
      const cs = await api.get<Conversation[]>(`/conversations?project_id=${id}`);
      setConversations(Array.isArray(cs) ? cs : []);
    } catch {
      setConversations([]);
    }
    try {
      const ws = await api.get<Workspace[]>(`/projects/${id}/workspaces`);
      setWorkspaces(Array.isArray(ws) ? ws : []);
    } catch {
      setWorkspaces([]);
    }
    await loadMemory();
    try {
      const all = await api.get<any[]>("/artifacts");
      // filter to those whose execution belongs? We don't have project mapping; keep all for now but mark
      setArtifacts(Array.isArray(all) ? all : []);
    } catch {
      setArtifacts([]);
    }
  };

  useEffect(() => {
    if (user && Number.isFinite(id)) {
      loadProject();
      loadDetail();
    }
  }, [user, id]);

  // preview detection
  useEffect(() => {
    if (!user || !Number.isFinite(id)) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await api.get<any>(`/projects/${id}/preview`);
        if (cancelled) return;
        const aid = res?.artifact_id ?? res?.id ?? (typeof res === "number" ? res : null);
        if (aid) {
          setPreviewArtifactId(Number(aid));
        } else {
          setPreviewArtifactId(null);
        }
      } catch {
        if (!cancelled) setPreviewArtifactId(null);
      } finally {
        if (!cancelled) setPreviewChecked(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user, id]);

  // load preview iframe url when artifact resolves
  useEffect(() => {
    if (!previewArtifactId) {
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }
    let cancelled = false;
    let createdUrl: string | null = null;
    (async () => {
      try {
        const meta = await api.get<any>(`/artifacts/${previewArtifactId}`);
        const ct = meta?.content_type;
        if (isImageContentType(ct)) {
          const url = await fetchArtifactBlob(previewArtifactId);
          if (!cancelled) {
            setPreviewUrl((prev) => { if (prev) URL.revokeObjectURL(prev); return url; });
            createdUrl = url;
          } else if (url) URL.revokeObjectURL(url);
        } else {
          const contentRes = await api.get<any>(`/artifacts/${previewArtifactId}/content`);
          const content = contentRes?.content;
          if (typeof content === "string") {
            const blob = new Blob([content], { type: ct || "text/html" });
            const url = URL.createObjectURL(blob);
            if (!cancelled) {
              setPreviewUrl((prev) => { if (prev) URL.revokeObjectURL(prev); return url; });
              createdUrl = url;
            } else URL.revokeObjectURL(url);
          } else {
            const url = await fetchArtifactBlob(previewArtifactId);
            if (!cancelled) {
              setPreviewUrl((prev) => { if (prev) URL.revokeObjectURL(prev); return url; });
              createdUrl = url;
            } else if (url) URL.revokeObjectURL(url);
          }
        }
      } catch {
        if (!cancelled) setPreviewUrl((prev) => { if (prev) URL.revokeObjectURL(prev); return null; });
      }
    })();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [previewArtifactId]);

  // thumbnail for header
  useEffect(() => {
    if (!project) return;
    const type = projectType(project);
    if (type !== "Website" && type !== "Application") return;
    let cancelled = false;
    let createdUrl: string | null = null;
    fetchProjectThumbnail(project.id).then((url) => {
      if (cancelled) {
        if (url) URL.revokeObjectURL(url);
        return;
      }
      setThumbUrl((prev) => { if (prev) URL.revokeObjectURL(prev); return url; });
      createdUrl = url;
    });
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [project]);

  const isWeb = useMemo(() => {
    const t = project ? projectType(project) : "General";
    return t === "Website" || t === "Application";
  }, [project]);

  const tabs = useMemo(() => {
    const t: { id: string; label: string }[] = [
      { id: "overview", label: "Overview" },
      { id: "conversations", label: "Conversations" },
      { id: "files", label: "Files" },
      { id: "memory", label: "Memory" },
      { id: "artifacts", label: "Artifacts" },
      { id: "instructions", label: "Instructions" },
    ];
    if (isWeb && previewChecked && previewArtifactId) {
      t.splice(1, 0, { id: "preview", label: "Preview" });
    }
    return t;
  }, [isWeb, previewChecked, previewArtifactId]);

  const handleToggleFavorite = async () => {
    if (!project) return;
    const next = !isFavorite(project);
    setProject({ ...project, is_favorite: next });
    setLocalFlag(project.id, "fav", next);
    try {
      const updated = await api.patch<Project>(`/projects/${project.id}`, { is_favorite: next });
      setProject(updated);
    } catch {
      // keep local
    }
  };

  const handleSaveInstr = async () => {
    if (!project) return;
    setSavingInstr(true);
    setError(null);
    try {
      const updated = await api.patch<Project>(`/projects/${project.id}`, { instructions: instrDraft });
      setProject(updated);
      setEditingInstr(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save instructions");
    } finally {
      setSavingInstr(false);
    }
  };

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project || !wsName.trim()) return;
    try {
      await api.post(`/projects/${project.id}/workspaces`, { name: wsName, path: wsPath || null });
      setWsName("");
      setWsPath("");
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create workspace");
    }
  };

  const handleDeleteWorkspace = async (wsId: number) => {
    if (!project) return;
    try {
      await api.delete(`/projects/${project.id}/workspaces/${wsId}`);
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete workspace");
    } finally {
      setPendingDeleteWs(null);
    }
  };

  const handleDeleteConversation = async (convId: number) => {
    try {
      await api.delete(`/conversations/${convId}`);
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete conversation");
    } finally {
      setPendingDeleteConv(null);
    }
  };

  const handleMoveConversation = async (convId: number, targetProjectId: number | null) => {
    try {
      await api.post(`/conversations/${convId}/move`, { project_id: targetProjectId });
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to move conversation");
    }
  };

  const handleNewChat = async () => {
    if (!project) return;
    try {
      const conv = await api.post<Conversation>("/conversations", {
        title: "New chat",
        project_id: project.id,
      });
      setSelectedConvId(conv.id);
      setTab("conversations");
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create conversation");
    }
  };

  const handleCreateConvForPreview = async () => {
    if (!project) return;
    try {
      const conv = await api.post<Conversation>("/conversations", {
        title: "New chat",
        project_id: project.id,
      });
      setSelectedConvId(conv.id);
      loadDetail();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create conversation");
    }
  };

  const viewportWidth = viewport === "desktop" ? "100%" : viewport === "tablet" ? "768px" : "375px";

  if (loading || loadingProject) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user) return null;
  if (!project) {
    return (
      <div className="p-6">
        {error && <ErrorBanner message={error} />}
        <p className="text-[var(--muted)]">Project not found.</p>
      </div>
    );
  }

  const type = projectType(project);

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Header */}
      <div className="px-5 pt-6 sm:px-8">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex min-w-0 items-start gap-4">
          <span className={`chip-icon tone-${PROJECT_TONE[type]} h-12 w-12 rounded-2xl [&_svg]:h-6 [&_svg]:w-6`} aria-hidden="true">
            <TypeIcon type={type} />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-[26px] font-semibold leading-tight tracking-[-0.03em] text-[var(--text)]">{project.name}</h1>
              <ProjectTypeChip type={type} />
            </div>
            {project.description && (
              <p className="text-sm text-[var(--muted)] mt-1">{project.description}</p>
            )}
            <p className="text-xs text-[var(--muted)] mt-1">
              Updated {relativeTime(project.updated_at || project.created_at)}
            </p>
          </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleToggleFavorite}
              aria-label="Favorite"
              className={`btn-secondary rounded-xl border p-2 ${isFavorite(project) ? "text-[var(--accent)]" : "text-[var(--muted)]"}`}
            >
              <Star size={16} className={isFavorite(project) ? "fill-[var(--accent)]" : ""} />
            </button>
            <Button variant="secondary" size="sm" onClick={() => setTab("instructions")}>
              <Settings size={14} /> Settings
            </Button>
            <Button size="sm" onClick={handleNewChat}>
              <Plus size={14} /> New chat
            </Button>
          </div>
        </div>
      </div>

      {error && (
        <div className="px-6 pt-3">
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
        </div>
      )}

      <div className="px-5 pt-5 sm:px-8">
        <Tabs tabs={tabs} value={tab} onChange={setTab} />
      </div>

      <div className="flex-1 overflow-auto px-5 py-5 sm:px-8">
        {tab === "overview" && (
          <div className="space-y-4 max-w-3xl">
            <Card>
              <h3 className="font-semibold mb-2">About</h3>
              <p className="text-sm text-[var(--text-secondary)]">{project.description || "No description."}</p>
              <p className="text-xs text-[var(--muted)] mt-3">
                Project context attached: instructions + description.
                {isWeb && !previewArtifactId && previewChecked && (
                  <span className="block mt-2 text-amber-400">
                    No preview available yet. Add a website/application artifact to enable preview.
                  </span>
                )}
              </p>
            </Card>
            <Card>
              <h3 className="font-semibold mb-2">Summary</h3>
              <dl className="grid grid-cols-2 gap-4 pt-1 sm:grid-cols-4">
                {[
                  ["Conversations", conversations.length],
                  ["Workspaces", workspaces.length],
                  ["Memory documents", memoryDocs.length],
                  ["Artifacts", artifacts.length],
                ].map(([label, n]) => (
                  <div key={label}>
                    <dt className="text-[12.5px] text-[var(--muted)]">{label}</dt>
                    <dd className="mt-0.5 text-[24px] font-semibold tabular-nums">{n}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          </div>
        )}

        {tab === "preview" && isWeb && (
          <div className="flex gap-4 h-full min-h-0">
            {/* conversation left */}
            <div className="flex-1 min-w-0 flex flex-col border border-[var(--border)] rounded-[18px] overflow-hidden">
              <div className="px-3 py-2 border-b border-[var(--border)] text-xs text-[var(--muted)] flex items-center justify-between">
                <span>Conversation</span>
                <Button size="sm" variant="secondary" onClick={handleCreateConvForPreview}>
                  <Plus size={12} /> New
                </Button>
              </div>
              <div className="flex-1 min-h-0">
                <ProjectChat
                  projectId={project.id}
                  conversationId={selectedConvId}
                  onConversationCreated={(id) => setSelectedConvId(id)}
                />
              </div>
              {conversations.length > 0 && (
                <div className="border-t border-[var(--border)] p-2 max-h-32 overflow-auto">
                  {conversations.map((c) => (
                    <button
                      key={c.id}
                      onClick={() => setSelectedConvId(c.id)}
                      className={`block w-full text-left text-xs px-2 py-1 rounded ${selectedConvId === c.id ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--muted)]"}`}
                    >
                      {c.title || `Conversation #${c.id}`}
                    </button>
                  ))}
                </div>
              )}
            </div>
            {/* preview right */}
            <div className="flex-1 min-w-0 flex flex-col border border-[var(--border)] rounded-[18px] overflow-hidden">
              <div className="px-3 py-2 border-b border-[var(--border)] flex items-center justify-between gap-2">
                <span className="text-xs text-[var(--muted)]">Preview</span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => setViewport("desktop")}
                    className={`p-1 rounded ${viewport === "desktop" ? "text-[var(--accent)]" : "text-[var(--muted)]"}`}
                    aria-label="Desktop"
                  >
                    <Monitor size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewport("tablet")}
                    className={`p-1 rounded ${viewport === "tablet" ? "text-[var(--accent)]" : "text-[var(--muted)]"}`}
                    aria-label="Tablet"
                  >
                    <Tablet size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewport("mobile")}
                    className={`p-1 rounded ${viewport === "mobile" ? "text-[var(--accent)]" : "text-[var(--muted)]"}`}
                    aria-label="Mobile"
                  >
                    <Smartphone size={14} />
                  </button>
                  {previewUrl && (
                    <a
                      href={previewUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="p-1 text-[var(--muted)] hover:text-[var(--text)]"
                      aria-label="Open in tab"
                    >
                      <ExternalLink size={14} />
                    </a>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      // refresh preview url
                      if (previewArtifactId) {
                        setPreviewArtifactId(null);
                        setTimeout(() => setPreviewArtifactId(previewArtifactId), 0);
                      }
                    }}
                    className="p-1 text-[var(--muted)] hover:text-[var(--text)]"
                    aria-label="Refresh"
                  >
                    <RefreshCw size={14} />
                  </button>
                </div>
              </div>
              <div className="flex-1 overflow-auto bg-[var(--bg)] flex items-start justify-center p-4">
                <div
                  style={{ width: viewportWidth, maxWidth: "100%" }}
                  className="h-full min-h-[400px] border border-[var(--border)] bg-white"
                >
                  {previewUrl ? (
                    <iframe
                      src={previewUrl}
                      sandbox="allow-scripts"
                      className="w-full h-full"
                      title="Project preview"
                    />
                  ) : (
                    <div className="flex items-center justify-center h-full text-[var(--muted)] text-sm">
                      Loading preview…
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {tab === "conversations" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-[var(--text)]">Conversations</h3>
              <Button size="sm" onClick={handleNewChat}>
                <Plus size={14} /> New chat
              </Button>
            </div>
            {conversations.length === 0 ? (
              <EmptyState title="No conversations yet" description="Start a new chat for this project." />
            ) : (
              <div className="space-y-2">
                {conversations.map((c) => (
                  <Card key={c.id} className="flex items-center justify-between py-3">
                    <div>
                      <div className="text-sm font-medium text-[var(--text)]">{c.title || `Conversation #${c.id}`}</div>
                      <div className="text-xs text-[var(--muted)]">#{c.id}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setSelectedConvId(c.id);
                          setTab("conversations");
                        }}
                      >
                        Open
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleMoveConversation(c.id, null)}
                      >
                        Move out
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        onClick={() => setPendingDeleteConv(c.id)}
                      >
                        <Trash2 size={12} />
                      </Button>
                    </div>
                  </Card>
                ))}
              </div>
            )}
            {selectedConvId && (
              <Card className="h-[420px] flex flex-col p-0 overflow-hidden">
                <ProjectChat
                  projectId={project.id}
                  conversationId={selectedConvId}
                  onConversationCreated={(id) => setSelectedConvId(id)}
                />
              </Card>
            )}
            <p className="text-xs text-[var(--muted)]">
              Conversations can be moved between projects.
            </p>
          </div>
        )}

        {tab === "files" && (
          <div className="space-y-4 max-w-3xl">
            <ProjectFiles projectId={project.id} />
            <Card>
              <h3 className="font-semibold mb-3">Workspaces</h3>
              <form onSubmit={handleCreateWorkspace} className="flex gap-2 mb-3">
                <Input placeholder="Workspace name" value={wsName} onChange={(e) => setWsName(e.target.value)} />
                <Input placeholder="Path (optional)" value={wsPath} onChange={(e) => setWsPath(e.target.value)} />
                <Button type="submit">Add</Button>
              </form>
              {workspaces.length === 0 ? (
                <EmptyState title="No workspaces" />
              ) : (
                <div className="space-y-2">
                  {workspaces.map((w) => (
                    <div
                      key={w.id}
                      className="flex items-center justify-between border-b border-[var(--border)] py-2 text-sm"
                    >
                      <div>
                        {w.name}{" "}
                        {w.path ? <span className="text-[var(--muted)]">({w.path})</span> : null}
                      </div>
                      <Button size="sm" variant="danger" onClick={() => setPendingDeleteWs(w.id)}>
                        Delete
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <div className="flex items-center justify-between gap-2 mb-2">
                <h3 className="font-semibold">Project memory</h3>
                <Button size="sm" variant="secondary" onClick={() => setTab("memory")}>
                  Open Memory tab
                </Button>
              </div>
              <p className="text-xs text-[var(--muted)] mb-2">
                Indexed documents are searchable context — not workspace folders or artifacts.
              </p>
              {memoryDocs.length === 0 ? (
                <EmptyState title="No memory documents" description="Add one in the Memory tab." />
              ) : (
                <ul className="text-sm space-y-1">
                  {memoryDocs.map((doc) => (
                    <li key={doc.id} className="flex justify-between gap-2 border-b border-[var(--border)] py-1 last:border-b-0">
                      <span className="truncate">{doc.name}</span>
                      <span className="text-xs text-[var(--muted)] shrink-0">{doc.token_count ?? 0} tokens</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        )}

        {tab === "memory" && (
          <MemoryTab projectId={project.id} documents={memoryDocs} onChanged={loadMemory} />
        )}

        {tab === "artifacts" && (
          <div className="space-y-3 max-w-3xl">
            {artifacts.length === 0 ? (
              <EmptyState title="No artifacts" />
            ) : (
              artifacts.map((a: any) => (
                <Card key={a.id} className="flex items-center justify-between py-3">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-[var(--text)] truncate">
                      {a.name || `Artifact #${a.id}`}
                    </div>
                    <div className="text-xs text-[var(--muted)]">
                      {a.kind || ""} {a.content_type ? `· ${a.content_type}` : ""}
                    </div>
                  </div>
                  <Button size="sm" variant="secondary" onClick={() => downloadArtifact(a.id, a.name)}>
                    <Download size={12} /> Download
                  </Button>
                </Card>
              ))
            )}
          </div>
        )}

        {tab === "instructions" && (
          <div className="space-y-3 max-w-3xl">
            <Card>
              <div className="flex items-center justify-between mb-2">
                <h3 className="font-semibold">Instructions</h3>
                {!editingInstr && (
                  <Button size="sm" variant="secondary" onClick={() => setEditingInstr(true)}>
                    <Pencil size={12} /> Edit
                  </Button>
                )}
              </div>
              {editingInstr ? (
                <>
                  <textarea
                    value={instrDraft}
                    onChange={(e) => setInstrDraft(e.target.value)}
                    rows={8}
                    className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm text-[var(--text)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
                  />
                  <div className="flex justify-end gap-2 mt-3">
                    <Button variant="secondary" onClick={() => { setEditingInstr(false); setInstrDraft(project.instructions || ""); }}>
                      Cancel
                    </Button>
                    <Button onClick={handleSaveInstr} disabled={savingInstr}>
                      {savingInstr ? "Saving..." : "Save"}
                    </Button>
                  </div>
                </>
              ) : (
                <p className="text-sm text-[var(--muted)] whitespace-pre-wrap">
                  {project.instructions || "No instructions yet."}
                </p>
              )}
            </Card>
          </div>
        )}
      </div>
      <Dialog
        open={pendingDeleteWs !== null}
        onClose={() => setPendingDeleteWs(null)}
        title="Delete workspace?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDeleteWs(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => pendingDeleteWs !== null && handleDeleteWorkspace(pendingDeleteWs)}
            >
              Delete
            </Button>
          </>
        }
      >
        <p>Delete this workspace? Its files remain in artifacts. This cannot be undone.</p>
      </Dialog>
      <Dialog
        open={pendingDeleteConv !== null}
        onClose={() => setPendingDeleteConv(null)}
        title="Delete conversation?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDeleteConv(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => pendingDeleteConv !== null && handleDeleteConversation(pendingDeleteConv)}
            >
              Delete
            </Button>
          </>
        }
      >
        <p>Delete this conversation and its messages? This cannot be undone.</p>
      </Dialog>
    </div>
  );
}