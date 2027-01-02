"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { existingLinks, shareUrl, type ShareLink, type ShareTarget } from "@/lib/sharing";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import Spinner from "@/components/ui/Spinner";
import CopyLink from "@/components/share/CopyLink";

const COPY: Record<ShareTarget["kind"], { title: string; what: string; update?: string }> = {
  chat: {
    title: "Share this chat",
    what: "Anyone with the link can read the chat up to its latest message. Later messages stay private until you update the link.",
    update: "Update to the latest message",
  },
  preview: {
    title: "Share this preview",
    what: "Anyone with the link can open the preview and see its code. It shows this version until you update it.",
    update: "Update to this version",
  },
  file: { title: "Share this file", what: "Anyone with the link can view and download the file, including newer versions of it." },
  artifact: { title: "Share this file", what: "Anyone with the link can view and download the file." },
};

export default function ShareLinkDialog({
  open,
  onClose,
  target,
}: {
  open: boolean;
  onClose: () => void;
  target: ShareTarget;
}) {
  const [links, setLinks] = useState<ShareLink[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const text = COPY[target.kind];

  useEffect(() => {
    if (!open) return;
    let current = true;
    setLinks(null);
    setError(null);
    setDone(null);
    existingLinks(target)
      .then((l) => current && setLinks(l))
      .catch((e) => {
        if (!current) return;
        setLinks([]);
        setError(e instanceof Error ? e.message : "Couldn't load links");
      });
    return () => {
      current = false;
    };
    // The target's content can change while the window is open; its links don't.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const act = async (work: () => Promise<void>, message: string) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      await work();
      setDone(message);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const create = () =>
    act(async () => {
      const link = await api.post<ShareLink>("/shares", target);
      setLinks((prev) => [link, ...(prev || []).filter((l) => l.id !== link.id)]);
    }, "Link created.");

  const update = (link: ShareLink) =>
    act(async () => {
      const next =
        target.kind === "preview"
          ? await api.patch<ShareLink>(`/shares/${link.id}`, {
              content: target.content,
              language: target.language,
              title: target.title,
            })
          : await api.post<ShareLink>("/shares", target);
      setLinks((prev) => (prev || []).map((l) => (l.id === link.id ? next : l)));
    }, "Link updated.");

  const turnOff = (link: ShareLink) =>
    act(async () => {
      await api.delete(`/shares/${link.id}`);
      setLinks((prev) => (prev || []).filter((l) => l.id !== link.id));
    }, "Link switched off. It no longer opens.");

  return (
    <Dialog open={open} onClose={onClose} title={text.title}>
      <p className="text-[var(--text-secondary)]">{text.what}</p>
      {links === null ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : (
        <div className="mt-4 space-y-4">
          {links.map((link) => (
            <div key={link.id} className="space-y-2">
              {links.length > 1 ? <div className="truncate text-[13px] font-medium">{link.title}</div> : null}
              <CopyLink url={shareUrl(link.path)} />
              <div className="flex flex-wrap items-center gap-1 text-[13px] text-[var(--muted)]">
                <span className="mr-auto">{link.views === 1 ? "Opened once" : `Opened ${link.views} times`}</span>
                {text.update ? (
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => update(link)}>
                    {text.update}
                  </Button>
                ) : null}
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => turnOff(link)}>
                  Switch off
                </Button>
              </div>
            </div>
          ))}
          {links.length === 0 || target.kind === "preview" ? (
            <Button className="w-full" variant={links.length ? "secondary" : "primary"} disabled={busy} onClick={create}>
              {links.length ? "Create a separate link" : "Create link"}
            </Button>
          ) : null}
        </div>
      )}
      <p role="status" className="mt-3 min-h-5 text-[13px] text-[var(--text-secondary)]">
        {done}
      </p>
      {error ? (
        <p role="alert" className="text-[13px] text-[var(--danger)]">
          {error}
        </p>
      ) : null}
    </Dialog>
  );
}
