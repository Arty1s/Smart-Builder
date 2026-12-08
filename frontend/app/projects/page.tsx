"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import EmptyState from "@/components/ui/EmptyState";
import type { Conversation, Project, Workspace } from "@/lib/types";

export default function ProjectsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [artifacts, setArtifacts] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [wsName, setWsName] = useState("");
  const [wsPath, setWsPath] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [editingName, setEditingName] = useState("");

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const loadProjects = async () => {
    try {
      setProjects(await api.get<Project[]>("/projects"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load projects");
    }
  };

  const loadDetail = async (id: number) => {
    setSelectedId(id);
    try { setWorkspaces(await api.get<Workspace[]>(`/projects/${id}/workspaces`)); } catch { setWorkspaces([]); }
    try {
      const all = await api.get<Conversation[]>("/conversations");
      setConversations((all || []).filter((c) => c.project_id === id));
    } catch { setConversations([]); }
    try { setArtifacts(await api.get<any[]>("/artifacts")); } catch { setArtifacts([]); }
  };

  useEffect(() => {
    if (user) loadProjects();
  }, [user]);

  useEffect(() => {
    if (selectedId) loadDetail(selectedId);
  }, [selectedId]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setError(null);
    try {
      await api.post("/projects", { name, description, instructions });
      setName("");
      setDescription("");
      setInstructions("");
      loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  const saveEdit = async (id: number) => {
    setError(null);
    try {
      await api.patch(`/projects/${id}`, { name: editingName });
      setEditingName("");
      loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update project");
    }
  };

  const remove = async (id: number) => {
    if (!window.confirm("Delete this project? This cannot be undone.")) return;
    setError(null);
    try {
      await api.delete(`/projects/${id}`);
      if (selectedId === id) setSelectedId(null);
      loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete project");
    }
  };

  const createWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !wsName.trim()) return;
    try {
      await api.post(`/projects/${selectedId}/workspaces`, { name: wsName, path: wsPath || null });
      setWsName("");
      setWsPath("");
      loadDetail(selectedId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create workspace");
    }
  };

  const removeWorkspace = async (wsId: number) => {
    if (!selectedId) return;
    if (!window.confirm("Delete this workspace?")) return;
    try {
      await api.delete(`/projects/${selectedId}/workspaces/${wsId}`);
      loadDetail(selectedId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete workspace");
    }
  };

  const removeConversation = async (id: number) => {
    if (!window.confirm("Delete this conversation?")) return;
    try {
      await api.delete(`/conversations/${id}`);
      if (selectedId) loadDetail(selectedId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete conversation");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  const selected = projects.find((p) => p.id === selectedId) || null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Projects</h1>
      {error && <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">{error}</div>}

      <Card>
        <form onSubmit={create} className="flex gap-2 flex-wrap">
          <Input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <Input placeholder="Description" value={description} onChange={(e) => setDescription(e.target.value)} />
          <Input placeholder="Instructions" value={instructions} onChange={(e) => setInstructions(e.target.value)} />
          <Button type="submit">Create</Button>
        </form>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card className="lg:col-span-1 space-y-2">
          <h2 className="font-semibold">Projects</h2>
          {projects.length === 0 ? (
            <EmptyState title="No projects yet" />
          ) : (
            projects.map((p) => (
              <div
                key={p.id}
                className={`border-b border-gray-800 py-2 cursor-pointer ${selectedId === p.id ? "text-blue-400" : ""}`}
                onClick={() => setSelectedId(p.id)}
              >
                <div className="font-medium">{p.name}</div>
                <div className="text-xs text-gray-500">{p.description}</div>
                <div className="flex gap-2 mt-1">
                  <Button variant="secondary" onClick={(e) => { e.stopPropagation(); setEditingName(p.name); setSelectedId(p.id); }}>Edit</Button>
                  <Button variant="danger" onClick={(e) => { e.stopPropagation(); remove(p.id); }}>Delete</Button>
                </div>
              </div>
            ))
          )}
        </Card>

        <Card className="lg:col-span-2 space-y-4">
          {selected ? (
            <>
              <div>
                <h2 className="font-semibold">{selected.name}</h2>
                <p className="text-sm text-gray-400">{selected.description}</p>
                {editingName ? (
                  <div className="flex gap-2 mt-2">
                    <Input value={editingName} onChange={(e) => setEditingName(e.target.value)} />
                    <Button onClick={() => saveEdit(selected.id)}>Save</Button>
                    <Button variant="secondary" onClick={() => setEditingName("")}>Cancel</Button>
                  </div>
                ) : null}
              </div>

              <div>
                <h3 className="font-medium mb-1">Workspaces / files</h3>
                <form onSubmit={createWorkspace} className="flex gap-2 mb-2">
                  <Input placeholder="Workspace name" value={wsName} onChange={(e) => setWsName(e.target.value)} />
                  <Input placeholder="Path (optional)" value={wsPath} onChange={(e) => setWsPath(e.target.value)} />
                  <Button type="submit">Add</Button>
                </form>
                {workspaces.length === 0 ? (
                  <EmptyState title="No workspaces" />
                ) : (
                  workspaces.map((w) => (
                    <div key={w.id} className="flex items-center justify-between border-b border-gray-800 py-2 text-sm">
                      <div>{w.name} {w.path ? <span className="text-gray-500">({w.path})</span> : null}</div>
                      <Button variant="danger" onClick={() => removeWorkspace(w.id)}>Delete</Button>
                    </div>
                  ))
                )}
              </div>

              <div>
                <h3 className="font-medium mb-1">Conversations in project</h3>
                {conversations.length === 0 ? (
                  <EmptyState title="No conversations" />
                ) : (
                  conversations.map((c) => (
                    <div key={c.id} className="flex items-center justify-between border-b border-gray-800 py-2 text-sm">
                      <div>{c.title || `Conversation #${c.id}`}</div>
                      <Button variant="danger" onClick={() => removeConversation(c.id)}>Delete</Button>
                    </div>
                  ))
                )}
                <p className="text-xs text-gray-500 mt-2">
                  Conversations can be moved between projects from the chat sidebar.
                </p>
              </div>

              <div>
                <h3 className="font-medium mb-1">Artifacts (global)</h3>
                {artifacts.length === 0 ? (
                  <EmptyState title="No artifacts" />
                ) : (
                  artifacts.slice(0, 20).map((a: any) => (
                    <div key={a.id} className="text-sm border-b border-gray-800 py-1">
                      #{a.id} {a.name} {a.kind || ""}
                    </div>
                  ))
                )}
              </div>
            </>
          ) : (
            <EmptyState title="Select a project" />
          )}
        </Card>
      </div>
    </div>
  );
}