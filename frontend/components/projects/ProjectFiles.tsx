"use client";

import { useCallback, useEffect, useState } from "react";
import { api, downloadProjectFile, fetchProjectFileBlob } from "@/lib/api";
import type { ProjectFile, ProjectFileVersion } from "@/lib/api";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import Input from "@/components/ui/Input";
import { Download, Eye, History, Pencil, Share2, Trash2, Upload } from "lucide-react";
import ShareLinkDialog from "@/components/share/ShareLinkDialog";

function fmtSize(bytes?: number | null): string {
  if (bytes === null || bytes === undefined) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fmtDate(v?: string | null): string {
  if (!v) return "-";
  try {
    return new Date(v).toLocaleString();
  } catch {
    return String(v);
  }
}

function isImageFile(f: ProjectFile): boolean {
  const ct = (f.content_type || "").toLowerCase();
  if (ct.startsWith("image/")) return true;
  const ext = (f.name || "").toLowerCase().split(".").pop();
  return ["png", "jpg", "jpeg", "webp"].includes(ext || "");
}

function normalizeVersions(res: any): ProjectFileVersion[] {
  const list = Array.isArray(res) ? res : Array.isArray(res?.versions) ? res.versions : [];
  return [...list].sort((a, b) => (b?.version ?? 0) - (a?.version ?? 0));
}

function extractCurrentVersion(err: any): number | null {
  if (!err) return null;
  // ApiError-like
  const body = err.body;
  const tryParse = (text: any) => {
    try {
      const parsed = typeof text === "string" ? JSON.parse(text) : text;
      if (!parsed) return null;
      const detail = parsed.detail ?? parsed;
      if (detail && typeof detail === "object") {
        if (detail.current_version != null) return Number(detail.current_version);
        if (detail.currentVersion != null) return Number(detail.currentVersion);
        if (detail.version != null) return Number(detail.version);
      }
      if (typeof detail === "string") {
        const m =
          detail.match(/current[_ ]?version\D*(\d+)/i) ||
          detail.match(/version\D*(\d+)/i);
        if (m) return Number(m[1]);
      }
      if (parsed.current_version != null) return Number(parsed.current_version);
      if (parsed.currentVersion != null) return Number(parsed.currentVersion);
      return null;
    } catch {
      return null;
    }
  };
  let v = tryParse(body);
  if (v != null && !Number.isNaN(v)) return v;
  v = tryParse(err.message);
  if (v != null && !Number.isNaN(v)) return v;
  const m =
    String(err.message || "").match(/current[_ ]?version\D*(\d+)/i) ||
    String(err.message || "").match(/version\D*(\d+)/i);
  if (m) return Number(m[1]);
  return null;
}

export default function ProjectFiles({
  projectId,
  readOnly = false,
  onPreview,
}: {
  projectId: number;
  readOnly?: boolean;
  /** Opens an HTML file in the canvas. */
  onPreview?: (file: ProjectFile) => void;
}) {
  const [sharing, setSharing] = useState<ProjectFile | null>(null);
  const [files, setFiles] = useState<ProjectFile[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [folder, setFolder] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);

  const [dragOver, setDragOver] = useState(false);

  const [pendingDelete, setPendingDelete] = useState<ProjectFile | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [editing, setEditing] = useState<ProjectFile | null>(null);
  const [editName, setEditName] = useState("");
  const [editFolder, setEditFolder] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // History / versions
  const [historyFile, setHistoryFile] = useState<ProjectFile | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [versions, setVersions] = useState<ProjectFileVersion[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [pendingRollbackVersion, setPendingRollbackVersion] = useState<number | null>(null);
  const [rollingBack, setRollingBack] = useState(false);
  const [rollbackError, setRollbackError] = useState<string | null>(null);

  // Replace / conflict
  const [replaceError, setReplaceError] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);

  // Thumbnails
  const [thumbUrls, setThumbUrls] = useState<Record<number, string>>({});

  const [currentVersions, setCurrentVersions] = useState<Record<number, number>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get<any>(`/projects/${projectId}/files`);
      const list = Array.isArray(res) ? res : Array.isArray(res?.files) ? res.files : [];
      setFiles(list);
      // track versions if present
      setCurrentVersions((prev) => {
        const next = { ...prev };
        for (const f of list) {
          if (f && typeof f.version === "number") next[f.id] = f.version;
        }
        return next;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load files");
      setFiles([]);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    if (Number.isFinite(projectId)) load();
  }, [projectId, load]);

  // thumbnails
  useEffect(() => {
    let cancelled = false;
    const created: string[] = [];
    (async () => {
      const images = files.filter(isImageFile);
      const next = { ...thumbUrls };
      await Promise.all(
        images.map(async (f) => {
          if (next[f.id]) return;
          const url = await fetchProjectFileBlob(projectId, f.id);
          if (!cancelled && url) {
            next[f.id] = url;
            created.push(url);
            setThumbUrls({ ...next });
          }
        })
      );
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [files, projectId]);

  const handleUpload = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!file) {
      setUploadError("Choose a file to upload.");
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      if (folder.trim()) form.append("folder", folder.trim());
      await api.post(`/projects/${projectId}/files`, form);
      setFile(null);
      setFolder("");
      setInputKey((k) => k + 1);
      await load();
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f) setFile(f);
  };

  const handleDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    setError(null);
    try {
      await api.delete(`/projects/${projectId}/files/${pendingDelete.id}`);
      setPendingDelete(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Delete failed");
    } finally {
      setDeleting(false);
    }
  };

  const openEdit = (f: ProjectFile) => {
    setEditing(f);
    setEditName(f.name || "");
    setEditFolder(f.folder || "");
    setEditError(null);
  };

  const handleEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setSavingEdit(true);
    setEditError(null);
    try {
      await api.patch(`/projects/${projectId}/files/${editing.id}`, {
        name: editName.trim() || editing.name,
        folder: editFolder.trim() === "" ? null : editFolder.trim(),
      });
      setEditing(null);
      await load();
    } catch (e) {
      setEditError(e instanceof Error ? e.message : "Update failed");
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDownload = async (f: ProjectFile) => {
    setError(null);
    try {
      await downloadProjectFile(projectId, f.id, f.name);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Download failed");
    }
  };

  const loadVersions = useCallback(
    async (f: ProjectFile) => {
      setVersionsLoading(true);
      setVersionsError(null);
      try {
        const res = await api.get<any>(`/projects/${projectId}/files/${f.id}/versions`);
        const list = normalizeVersions(res);
        setVersions(list);
        if (list.length > 0 && typeof list[0].version === "number") {
          setCurrentVersions((prev) => ({ ...prev, [f.id]: list[0].version }));
        }
      } catch (e) {
        setVersionsError(e instanceof Error ? e.message : "Failed to load versions");
        setVersions([]);
      } finally {
        setVersionsLoading(false);
      }
    },
    [projectId]
  );

  const openHistory = (f: ProjectFile) => {
    setHistoryFile(f);
    setHistoryOpen(true);
    setVersions([]);
    setRollbackError(null);
    loadVersions(f);
  };

  const closeHistory = () => {
    setHistoryOpen(false);
    setHistoryFile(null);
    setVersions([]);
    setRollbackError(null);
  };

  const handleRowRollback = (version: number) => {
    setPendingRollbackVersion(version);
    setHistoryOpen(false);
  };

  const cancelRollback = () => {
    setPendingRollbackVersion(null);
    setRollbackError(null);
    setHistoryOpen(true);
  };

  const confirmRollback = async () => {
    if (!historyFile || pendingRollbackVersion === null) return;
    setRollingBack(true);
    setRollbackError(null);
    try {
      await api.post(`/projects/${projectId}/files/${historyFile.id}/rollback`, {
        version: pendingRollbackVersion,
      });
      setPendingRollbackVersion(null);
      // refresh
      await loadVersions(historyFile);
      setHistoryOpen(true);
      await load();
    } catch (e) {
      setRollbackError(e instanceof Error ? e.message : "Rollback failed");
    } finally {
      setRollingBack(false);
    }
  };

  const handleReplace = async (f: ProjectFile, selected: File | null) => {
    if (!selected) return;
    setReplacing(true);
    setReplaceError(null);
    try {
      const expected = currentVersions[f.id] ?? f.version ?? null;
      const form = new FormData();
      form.append("file", selected);
      if (expected != null) form.append("expected_version", String(expected));
      await api.put(`/projects/${projectId}/files/${f.id}/content`, form);
      await load();
    } catch (e) {
      const v = extractCurrentVersion(e);
      if (e && (e as any).status === 409) {
        if (v != null) {
          setReplaceError(
            `This file changed since you opened it (current version ${v}). Refresh and try again.`
          );
        } else {
          setReplaceError("This file changed since you opened it. Refresh and try again.");
        }
      } else {
        setReplaceError(e instanceof Error ? e.message : "Replace failed");
      }
    } finally {
      setReplacing(false);
    }
  };

  return (
    <div className="space-y-4">
      {readOnly ? null : (
      <Card>
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold">Project files</h3>
          <span className="text-xs text-[var(--muted)]">{files.length} file(s)</span>
        </div>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
          className={`mb-3 rounded-md border border-dashed p-3 text-center text-xs ${
            dragOver
              ? "border-[var(--accent)] bg-[var(--accent-subtle)]"
              : "border-[var(--border)] bg-[var(--panel)]"
          }`}
        >
          Drag and drop a file here, or use the picker below.
        </div>

        <form onSubmit={handleUpload} className="space-y-3">
          <div className="flex flex-wrap gap-2 items-center">
            <input
              key={inputKey}
              type="file"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="text-xs max-w-[260px]"
              aria-label="Choose file"
            />
            <Input
              placeholder="Folder (optional)"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
              className="flex-1 min-w-[140px]"
            />
            <Button type="submit" size="sm" disabled={uploading || !file}>
              <Upload size={12} /> {uploading ? "Uploading..." : "Upload"}
            </Button>
          </div>
          {file && (
            <p className="text-xs text-[var(--muted)]">
              Selected: {file.name} ({fmtSize(file.size)})
            </p>
          )}
          {uploadError && (
            <p role="alert" className="text-xs text-red-600 dark:text-red-400">
              {uploadError}
            </p>
          )}
        </form>
      </Card>
      )}

      <Card>
        <h3 className="font-semibold mb-3">Files</h3>
        {loading && <p className="text-sm text-[var(--muted)]">Loading...</p>}
        {error && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mb-2">
            {error}
          </p>
        )}
        {replaceError && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mb-2">
            {replaceError}
          </p>
        )}
        {!loading && files.length === 0 ? (
          <EmptyState title="No files yet" description={readOnly ? "Files added to this project show up here." : "Upload a file to get started."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                  <th className="py-2">Name</th>
                  <th className="py-2">Folder</th>
                  <th className="py-2">Size</th>
                  <th className="py-2">Date</th>
                  <th className="py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.id} className="border-b border-[var(--border)]">
                    <td className="py-2 truncate max-w-[200px]">
                      <div className="flex items-center gap-2">
                        {isImageFile(f) && thumbUrls[f.id] && (
                          <img
                            src={thumbUrls[f.id]}
                            alt={f.name}
                            className="h-10 w-10 object-cover rounded"
                          />
                        )}
                        {f.name}
                      </div>
                    </td>
                    <td className="py-2 text-xs text-[var(--muted)]">{f.folder || "-"}</td>
                    <td className="py-2 text-xs">{fmtSize(f.size)}</td>
                    <td className="py-2 text-xs text-[var(--muted)]">{fmtDate(f.updated_at || f.created_at)}</td>
                    <td className="py-2 flex gap-2 flex-wrap items-center">
                      {onPreview && /\.html?$/i.test(f.name) ? (
                        <Button size="sm" variant="secondary" onClick={() => onPreview(f)}>
                          <Eye size={12} /> Preview
                        </Button>
                      ) : null}
                      <Button size="sm" variant="secondary" aria-label={`Download ${f.name}`} onClick={() => handleDownload(f)}>
                        <Download size={12} />
                      </Button>
                      {readOnly ? null : (
                      <>
                      <Button size="sm" variant="secondary" aria-label={`Share ${f.name}`} onClick={() => setSharing(f)}>
                        <Share2 size={12} />
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => openEdit(f)}>
                        <Pencil size={12} />
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => openHistory(f)} aria-label="History">
                        <History size={12} />
                      </Button>
                      <input
                        type="file"
                        aria-label={`Replace ${f.name}`}
                        onChange={(e) => handleReplace(f, e.target.files?.[0] ?? null)}
                        className="text-xs max-w-[160px]"
                      />
                      <Button size="sm" variant="danger" onClick={() => setPendingDelete(f)}>
                        <Trash2 size={12} />
                      </Button>
                      </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {sharing ? (
        <ShareLinkDialog
          open
          onClose={() => setSharing(null)}
          target={{ kind: "file", project_id: projectId, project_file_id: sharing.id, title: sharing.name }}
        />
      ) : null}

      <Dialog
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete file?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button variant="danger" onClick={handleDelete} disabled={deleting}>
              {deleting ? "Deleting..." : "Delete"}
            </Button>
          </>
        }
      >
        <p>Delete {pendingDelete?.name}? This cannot be undone.</p>
      </Dialog>

      <Dialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        title="Rename / move file"
        footer={
          <>
            <Button variant="ghost" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button onClick={handleEdit} disabled={savingEdit}>
              {savingEdit ? "Saving..." : "Save"}
            </Button>
          </>
        }
      >
        <form onSubmit={handleEdit} className="space-y-3">
          <div>
            <label className="text-xs text-[var(--muted)]">Name</label>
            <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
          </div>
          <div>
            <label className="text-xs text-[var(--muted)]">Folder</label>
            <Input
              value={editFolder}
              onChange={(e) => setEditFolder(e.target.value)}
              placeholder="Folder (leave empty for root)"
            />
          </div>
          {editError && (
            <p role="alert" className="text-xs text-red-600 dark:text-red-400">{editError}</p>
          )}
        </form>
      </Dialog>

      <Dialog
        open={historyOpen}
        onClose={closeHistory}
        title={historyFile ? `History: ${historyFile.name}` : "History"}
        footer={
          <Button variant="ghost" onClick={closeHistory}>
            Close
          </Button>
        }
      >
        {versionsLoading && <p className="text-sm text-[var(--muted)]">Loading versions...</p>}
        {versionsError && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mb-2">
            {versionsError}
          </p>
        )}
        {!versionsLoading && versions.length === 0 && !versionsError && (
          <EmptyState title="No versions" description="No version history yet." />
        )}
        {versions.length > 0 && (
          <div className="space-y-2">
            {versions.map((v) => (
              <div
                key={v.version}
                className="flex flex-wrap items-center gap-3 border-b border-[var(--border)] py-2 text-xs"
              >
                <span className="font-medium">v{v.version}</span>
                <span>{fmtSize(v.size)}</span>
                <span className="text-[var(--muted)]">{fmtDate(v.created_at)}</span>
                <span className="text-[var(--muted)]">
                  execution: {v.execution_id ?? "-"}
                </span>
                <span className="text-[var(--muted)]">note: {v.note ?? "-"}</span>
                <Button size="sm" variant="secondary" onClick={() => handleRowRollback(v.version)}>
                  Rollback
                </Button>
              </div>
            ))}
          </div>
        )}
      </Dialog>

      <Dialog
        open={pendingRollbackVersion !== null}
        onClose={cancelRollback}
        title="Rollback to this version?"
        footer={
          <>
            <Button variant="ghost" onClick={cancelRollback}>
              Cancel
            </Button>
            <Button onClick={confirmRollback} disabled={rollingBack}>
              {rollingBack ? "Rolling back..." : "Rollback"}
            </Button>
          </>
        }
      >
        <p>
          Restore {historyFile?.name} to version {pendingRollbackVersion}? A new version will be created.
        </p>
        {rollbackError && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mt-2">
            {rollbackError}
          </p>
        )}
      </Dialog>
    </div>
  );
}