"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Input from "@/components/ui/Input";

export default function SettingsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [budget, setBudget] = useState("");
  const [prefs, setPrefs] = useState("");

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) {
      (async () => {
        try {
          const r = await api.get<{ limits: Record<string, unknown> }>("/admin/limits");
          setBudget(String(r.limits?.budget ?? ""));
        } catch {}
        setPrefs(localStorage.getItem("prefs") || "");
      })();
    }
  }, [user]);

  const save = async () => {
    localStorage.setItem("prefs", prefs);
    try {
      await api.put("/admin/limits", { limits: { budget: Number(budget) || 0 } });
    } catch {}
    alert("Saved");
  };

  if (loading) return <p>Loading...</p>;
  if (!user) return null;

  return (
    <div className="space-y-6 max-w-xl">
      <h1 className="text-2xl font-semibold">Settings</h1>
      <Card className="space-y-3">
        <div>
          <label className="text-sm text-gray-400">Preferences (JSON)</label>
          <Input value={prefs} onChange={(e) => setPrefs(e.target.value)} />
        </div>
        <div>
          <label className="text-sm text-gray-400">Budget limit</label>
          <Input value={budget} onChange={(e) => setBudget(e.target.value)} />
        </div>
        <Button onClick={save}>Save</Button>
      </Card>
    </div>
  );
}