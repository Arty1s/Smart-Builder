"use client";

import { useCallback, useEffect, useState } from "react";
import { api, downloadProjectFile } from "@/lib/api";
import type { ProjectFile } from "@/lib/api";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import Input from "@/components/ui/Input";
import { Download, Pencil, Trash2, Upload } from "lucide-react";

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

export default function ProjectFiles({ projectId }: { projectId: number }) {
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

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get<any>(`/projects/${projectId}/files`);
      const list = Array.isArray(res) ? res : Array.isArray(res?.files) ? res.files : [];
      setFiles(list);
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

  return (
    <div className="space-y-4">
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

      <Card>
        <h3 className="font-semibold mb-3">Files</h3>
        {loading && <p className="text-sm text-[var(--muted)]">Loading...</p>}
        {error && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mb-2">
            {error}
          </p>
        )}
        {!loading && files.length === 0 ? (
          <EmptyState title="No files yet" description="Upload a file to get started." />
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
                    <td className="py-2 truncate max-w-[200px]">{f.name}</td>
                    <td className="py-2 text-xs text-[var(--muted)]">{f.folder || "-"}</td>
                    <td className="py-2 text-xs">{fmtSize(f.size)}</td>
                    <td className="py-2 text-xs text-[var(--muted)]">{fmtDate(f.updated_at || f.created_at)}</td>
                    <td className="py-2 flex gap-2">
                      <Button size="sm" variant="secondary" onClick={() => handleDownload(f)}>
                        <Download size={12} />
                      </Button>
                      <Button size="sm" variant="secondary" onClick={() => openEdit(f)}>
                        <Pencil size={12} />
                      </Button>
                      <Button size="sm" variant="danger" onClick={() => setPendingDelete(f)}>
                        <Trash2 size={12} />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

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
    </div>
  );
}