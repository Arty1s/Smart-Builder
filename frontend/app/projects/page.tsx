"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";
import type { Project } from "@/lib/types";

export default function ProjectsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [projects, setProjects] = useState<Project[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async () => {
    try {
      const list = await api.get<Project[]>("/projects");
      setProjects(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (user) load();
  }, [user]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setError(null);
    try {
      await api.post("/projects", { name, description });
      setName("");
      setDescription("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  const saveEdit = async (id: number) => {
    setError(null);
    try {
      await api.patch(`/projects/${id}`, { name: editName });
      setEditing(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update project");
    }
  };

  const remove = async (id: number) => {
    setError(null);
    try {
      await api.delete(`/projects/${id}`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete project");
    }
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Projects</h1>
      {error && (
        <div className="text-sm text-red-400 bg-red-950/40 border border-red-900 rounded px-3 py-2">
          {error}
        </div>
      )}
      <Card>
        <form onSubmit={create} className="flex gap-2">
          <Input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <Input placeholder="Description" value={description} onChange={(e) => setDescription(e.target.value)} />
          <Button type="submit">Create</Button>
        </form>
      </Card>
      <div className="space-y-2">
        {projects.map((p) => (
          <Card key={p.id} className="flex items-center justify-between">
            <div>
              {editing === p.id ? (
                <Input value={editName} onChange={(e) => setEditName(e.target.value)} />
              ) : (
                <>
                  <div className="font-medium">{p.name}</div>
                  <div className="text-sm text-gray-400">{p.description}</div>
                </>
              )}
            </div>
            <div className="flex gap-2">
              {editing === p.id ? (
                <>
                  <Button onClick={() => saveEdit(p.id)}>Save</Button>
                  <Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
                </>
              ) : (
                <>
                  <Button variant="secondary" onClick={() => { setEditing(p.id); setEditName(p.name); }}>Edit</Button>
                  <Button variant="danger" onClick={() => remove(p.id)}>Delete</Button>
                </>
              )}
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}