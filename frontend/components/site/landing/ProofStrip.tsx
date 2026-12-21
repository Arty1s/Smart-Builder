"use client";

import { useEffect, useState } from "react";
import { publicApi, type PublicStats } from "@/lib/publicApi";

/**
 * Live proof pulled from the production registry and receipts. Every number
 * here is real; a figure only appears once there is enough data behind it,
 * and the whole strip stays hidden when there is nothing real to show.
 */
export default function ProofStrip() {
  const [stats, setStats] = useState<PublicStats | null>(null);

  useEffect(() => {
    let live = true;
    publicApi
      .stats()
      .then((s) => live && setStats(s))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  if (!stats || (!stats.providers.length && !stats.model_count)) return null;

  const figures = [
    stats.model_count > 0 && { v: String(stats.model_count), l: stats.model_count === 1 ? "model in the engine" : "models in the engine" },
    stats.providers.length > 0 && { v: String(stats.providers.length), l: stats.providers.length === 1 ? "AI provider" : "AI providers" },
    stats.completed_runs >= 100 && { v: stats.completed_runs.toLocaleString(), l: "runs completed" },
    stats.median_saving_pct != null && stats.median_saving_pct > 0 && {
      v: `${stats.median_saving_pct}%`,
      l: `median saving vs single-model, from ${stats.receipts.toLocaleString()} receipts`,
    },
  ].filter(Boolean) as { v: string; l: string }[];

  return (
    <div className="lx-proof">
      <div className="lx-proof-label">
        <span className="lx-pill-dot" /> Live from the engine
      </div>
      <div className="lx-proof-figs">
        {figures.map((f) => (
          <div key={f.l}>
            <b>{f.v}</b>
            <span>{f.l}</span>
          </div>
        ))}
      </div>
      {stats.providers.length > 0 && (
        <div className="lx-proof-providers">
          <span>Routes across</span>
          {stats.providers.map((p) => (
            <em key={p}>{p}</em>
          ))}
        </div>
      )}
    </div>
  );
}
