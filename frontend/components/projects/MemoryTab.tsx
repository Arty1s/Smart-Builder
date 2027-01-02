"use client";

import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import type {
  ContextPreview,
  MemoryDocument,
  MemorySearchHit,
} from "@/lib/types";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import Input from "@/components/ui/Input";

const MAX_BYTES = 200 * 1024;
const EXCLUDED_REASONS: Record<string, string> = {
  budget_exceeded: "did not fit the token budget",
  query_not_meaningful: "task text was too short to retrieve memory",
};

function byteSize(text: string): number {
  // Blob.length counts UTF-8 bytes in browsers and jsdom; no dependency needed.
  if (typeof Blob !== "undefined") return new Blob([text]).size;
  return text.length;
}

function contentTypeFor(filename: string): string {
  const ext = filename.toLowerCase().split(".").pop();
  if (ext === "md") return "text/markdown";
  if (ext === "csv") return "text/csv";
  if (ext === "json") return "application/json";
  return "text/plain";
}

function excludedReason(reason: string): string {
  return EXCLUDED_REASONS[reason] || reason;
}

export default function MemoryTab({
  projectId,
  documents,
  onChanged,
  readOnly = false,
  showPreview = true,
}: {
  projectId: number;
  documents: MemoryDocument[];
  onChanged: () => void;
  readOnly?: boolean;
  showPreview?: boolean;
}) {
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [contentType, setContentType] = useState("text/plain");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MemorySearchHit[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);

  const [task, setTask] = useState("");
  const [preview, setPreview] = useState<ContextPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);

  const [pendingDelete, setPendingDelete] = useState<MemoryDocument | null>(null);
  const [deleting, setDeleting] = useState(false);

  const reload = useCallback(() => onChanged(), [onChanged]);

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setUploadError(null);
    if (file.size > MAX_BYTES) {
      setUploadError("That file is larger than 200KB. Shorten it and try again.");
      return;
    }
    try {
      const text = await file.text();
      if (byteSize(text) > MAX_BYTES) {
        setUploadError("That file is larger than 200KB. Shorten it and try again.");
        return;
      }
      setContent(text);
      setContentType(contentTypeFor(file.name));
      if (!name.trim()) setName(file.name);
    } catch {
      setUploadError("Could not read that file. Try pasting the text instead.");
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    setUploadError(null);
    if (!name.trim() || !content.trim()) {
      setUploadError("Give the document a name and some text.");
      return;
    }
    const size = byteSize(content);
    if (size > MAX_BYTES) {
      setUploadError(`Document is too large (${Math.ceil(size / 1024)}KB). Maximum is 200KB.`);
      return;
    }
    setUploading(true);
    try {
      await api.post(`/projects/${projectId}/documents`, {
        name: name.trim(),
        content,
        content_type: contentType,
      });
      setName("");
      setContent("");
      setContentType("text/plain");
      reload();
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    setSearchError(null);
    try {
      setHits(await api.post<MemorySearchHit[]>(`/projects/${projectId}/search`, { query: query.trim(), k: 8 }));
    } catch (err) {
      setHits([]);
      setSearchError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setSearching(false);
    }
  };

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!task.trim()) return;
    setPreviewing(true);
    setPreviewError(null);
    try {
      setPreview(
        await api.get<ContextPreview>(
          `/projects/${projectId}/context-preview?task=${encodeURIComponent(task.trim())}&budget_tokens=3000`
        )
      );
    } catch (err) {
      setPreview(null);
      setPreviewError(err instanceof Error ? err.message : "Preview failed");
    } finally {
      setPreviewing(false);
    }
  };

  const handleDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await api.delete(`/projects/${projectId}/documents/${pendingDelete.id}`);
      reload();
      setHits((prev) =>
        prev ? prev.filter((h) => h.document_id !== pendingDelete.id) : prev
      );
      setPreview(null);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setDeleting(false);
      setPendingDelete(null);
    }
  };

  return (
    <div className="space-y-4 max-w-3xl">
      <p className="text-sm text-[var(--muted)]">
        Memory documents are indexed for retrieval. Skept uses matching passages when building
        context for a task. These are separate from workspace folders and artifacts.
      </p>

      {readOnly ? null : (
      <Card>
        <h3 className="font-semibold mb-3">Add a document</h3>
        <form onSubmit={handleUpload} className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <Input
              aria-label="Document name"
              placeholder="Name (e.g. architecture-notes.md)"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="flex-1 min-w-[200px]"
            />
            <label className="inline-flex items-center gap-2 text-xs text-[var(--muted)]">
              <span>From file</span>
              <input
                type="file"
                accept=".md,.txt,.csv,.json,text/plain,text/markdown,text/csv,application/json"
                aria-label="Upload text file"
                onChange={(e) => handleFile(e.target.files?.[0])}
                className="text-xs max-w-[240px]"
              />
            </label>
          </div>
          <textarea
            aria-label="Document text"
            placeholder="Paste text here, or choose a .md / .txt / .csv / .json file (max 200KB)."
            rows={6}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            className="w-full bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm text-[var(--text)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
          />
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-2">
              <label htmlFor="memory-content-type" className="text-xs text-[var(--muted)]">
                Type
              </label>
              <select
                id="memory-content-type"
                value={contentType}
                onChange={(e) => setContentType(e.target.value)}
                className="bg-[var(--panel)] border border-[var(--border)] rounded-md px-2 py-1 text-xs"
              >
                <option value="text/plain">text/plain</option>
                <option value="text/markdown">text/markdown</option>
                <option value="text/csv">text/csv</option>
                <option value="application/json">application/json</option>
              </select>
              <span className="text-xs text-[var(--muted)]">
                {Math.ceil(byteSize(content) / 1024)}KB / 200KB
              </span>
            </div>
            <Button type="submit" size="sm" disabled={uploading}>
              {uploading ? "Adding…" : "Add to memory"}
            </Button>
          </div>
          {uploadError && (
            <p role="alert" className="text-xs text-red-600 dark:text-red-400">
              {uploadError}
            </p>
          )}
        </form>
      </Card>
      )}

      <Card>
        <h3 className="font-semibold mb-3">Indexed documents</h3>
        {documents.length === 0 ? (
          <EmptyState
            title="No memory documents yet"
            description={readOnly ? "Documents added to this project show up here." : "Add a document above. Nothing is indexed until you do."}
          />
        ) : (
          <div className="space-y-2">
            {documents.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between gap-3 border-b border-[var(--border)] py-2 text-sm last:border-b-0"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{doc.name}</div>
                  <div className="text-xs text-[var(--muted)]">
                    {doc.content_type || "text/plain"} · {doc.token_count ?? 0} tokens · created{" "}
                    {doc.created_at ? new Date(doc.created_at).toLocaleString() : "not provided by API"}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <Badge variant={doc.status === "ready" ? "success" : "muted"}>
                    {doc.status || "unknown"}
                  </Badge>
                  {readOnly ? null : (
                    <Button size="sm" variant="danger" onClick={() => setPendingDelete(doc)}>
                      Delete
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <h3 className="font-semibold mb-3">Search memory</h3>
        <form onSubmit={handleSearch} className="flex gap-2">
          <Input
            aria-label="Search memory"
            placeholder="What should Skept look for?"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Button type="submit" size="sm" disabled={searching || !query.trim()}>
            {searching ? "Searching…" : "Search"}
          </Button>
        </form>
        {searchError && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mt-2">
            {searchError}
          </p>
        )}
        {hits !== null && (
          <div className="mt-3 space-y-2">
            {hits.length === 0 ? (
              <EmptyState
                title="No matching passages"
                description="Try different words, or add a document with that content."
              />
            ) : (
              hits.map((hit) => (
                <div key={hit.chunk_id} className="border-b border-[var(--border)] py-2 text-sm last:border-b-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium truncate">{hit.name || `Document #${hit.document_id}`}</span>
                    <Badge variant="accent">score {hit.score.toFixed(2)}</Badge>
                  </div>
                  <p className="text-xs text-[var(--muted)] mt-1 whitespace-pre-wrap">{hit.text}</p>
                </div>
              ))
            )}
          </div>
        )}
      </Card>

      {showPreview ? (
      <Card>
        <h3 className="font-semibold mb-3">Context preview</h3>
        <p className="text-xs text-[var(--muted)] mb-3">
          Shows what Skept would include for this task, in priority order, with the token budget.
        </p>
        <form onSubmit={handlePreview} className="flex gap-2">
          <Input
            aria-label="Task for context preview"
            placeholder="Describe a task"
            value={task}
            onChange={(e) => setTask(e.target.value)}
          />
          <Button type="submit" size="sm" disabled={previewing || !task.trim()}>
            {previewing ? "Building…" : "Preview context"}
          </Button>
        </form>
        {previewError && (
          <p role="alert" className="text-xs text-red-600 dark:text-red-400 mt-2">
            {previewError}
          </p>
        )}
        {preview && (
          <div className="mt-3 space-y-3 text-sm">
            <div className="flex items-center gap-2 flex-wrap">
              <span>
                {preview.tokens_used} / {preview.budget_tokens} tokens used
              </span>
              <Badge variant={preview.memory_used ? "success" : "muted"}>
                {preview.memory_used ? "memory included" : "no memory included"}
              </Badge>
            </div>
            {preview.segments.length === 0 ? (
              <EmptyState
                title="Nothing would be included"
                description="No instructions, history or matching memory for this task."
              />
            ) : (
              <div className="space-y-2">
                {preview.segments.map((seg, i) => (
                  <div key={`${seg.kind}-${i}`} className="border-b border-[var(--border)] pb-2 last:border-b-0">
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="default">{seg.kind}</Badge>
                      <span className="text-xs text-[var(--muted)]">{seg.tokens} tokens</span>
                    </div>
                    <p className="text-xs text-[var(--muted)] mt-1 whitespace-pre-wrap line-clamp-3">
                      {seg.text}
                    </p>
                  </div>
                ))}
              </div>
            )}
            {preview.excluded.length > 0 && (
              <div>
                <div className="text-xs font-medium mb-1">Excluded</div>
                <ul className="text-xs text-[var(--muted)] space-y-1">
                  {preview.excluded.map((item, i) => (
                    <li key={`${item.kind}-${i}`}>
                      {item.kind}: {excludedReason(item.reason)} ({item.tokens ?? 0} tokens)
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </Card>
      ) : null}

      <Dialog
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete memory document?"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button variant="danger" onClick={handleDelete} disabled={deleting}>
              {deleting ? "Deleting…" : "Delete"}
            </Button>
          </>
        }
      >
        <p>
          Delete <strong>{pendingDelete?.name}</strong> and its indexed chunks? This cannot be undone.
        </p>
      </Dialog>
    </div>
  );
}
