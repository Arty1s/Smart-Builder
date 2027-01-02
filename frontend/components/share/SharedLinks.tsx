"use client";

import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { api } from "@/lib/api";
import { shareUrl, type ShareLink } from "@/lib/sharing";
import Button from "@/components/ui/Button";

const KIND = { chat: "Chat", preview: "Preview", file: "File", artifact: "File" };

/** Public links someone can switch off, in one project or everywhere. */
export default function SharedLinks({ projectId }: { projectId?: number }) {
  const [links, setLinks] = useState<ShareLink[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    api
      .get<ShareLink[]>(`/shares${projectId ? `?project_id=${projectId}` : ""}`)
      .then((l) => current && setLinks(Array.isArray(l) ? l : []))
      .catch((e) => current && setError(e instanceof Error ? e.message : "Couldn't load links"));
    return () => {
      current = false;
    };
  }, [projectId]);

  const turnOff = async (link: ShareLink) => {
    setError(null);
    try {
      await api.delete(`/shares/${link.id}`);
      setLinks((prev) => (prev || []).filter((l) => l.id !== link.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't switch the link off");
    }
  };

  return (
    <div>
      {links?.length === 0 ? (
        <p className="text-sm text-[var(--muted)]">No public links. Use Share on a chat, a preview or a file to make one.</p>
      ) : null}
      <ul className="divide-y divide-[var(--border)]">
        {(links || []).map((l) => (
          <li key={l.id} className="flex items-center gap-3 py-2.5">
            <div className="min-w-0 flex-1">
              <a
                href={shareUrl(l.path)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex max-w-full items-center gap-1.5 text-sm font-medium hover:underline"
              >
                <span className="truncate">{l.title}</span>
                <ExternalLink size={12} className="shrink-0 text-[var(--muted)]" aria-hidden="true" />
              </a>
              <div className="text-[12.5px] text-[var(--muted)]">
                {KIND[l.kind]}, {l.views === 1 ? "opened once" : `opened ${l.views} times`}
              </div>
            </div>
            <Button size="sm" variant="secondary" onClick={() => turnOff(l)} aria-label={`Switch off the link to ${l.title}`}>
              Switch off
            </Button>
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="mt-2 text-[13px] text-[var(--danger)]">
          {error}
        </p>
      ) : null}
    </div>
  );
}
