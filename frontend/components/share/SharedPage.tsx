"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Code2, Download, Eye, X } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { apiBase } from "@/lib/projects";
import { extractBuilds, previewLanguage, type Build } from "@/lib/canvas";
import type { PublicShare } from "@/lib/sharing";
import type { ChatMessage } from "@/components/chat/MessageList";
import MessageList from "@/components/chat/MessageList";
import MarkdownContent from "@/components/chat/MarkdownContent";
import Logo from "@/components/brand/Logo";
import CanvasPanel from "@/components/canvas/CanvasPanel";
import { CanvasContext } from "@/components/canvas/CanvasContext";
import PreviewFrame from "@/components/canvas/PreviewFrame";
import Button from "@/components/ui/Button";
import IconButton from "@/components/ui/IconButton";
import Spinner from "@/components/ui/Spinner";

const MADE_BY: Record<PublicShare["kind"], string> = {
  chat: "A chat someone shared from Skept",
  preview: "Made by a Skept user, not by Skept",
  file: "A file someone shared from Skept",
  artifact: "A file someone shared from Skept",
};

/** What anyone with a public link sees. */
export default function SharedPage({ token }: { token: string }) {
  const [share, setShare] = useState<PublicShare | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showCode, setShowCode] = useState(false);

  useEffect(() => {
    let current = true;
    api
      .get<PublicShare>(`/public/shares/${token}`)
      .then((s) => {
        if (!current) return;
        setShare(s);
        document.title = `${s.title} · Skept`;
      })
      .catch((e) => {
        if (!current) return;
        setError(
          e instanceof ApiError && e.status === 404
            ? "This link was switched off or never existed."
            : "The page couldn't be loaded. Try again in a moment."
        );
      });
    return () => {
      current = false;
    };
  }, [token]);

  if (error) {
    return (
      <main className="app flex min-h-screen w-full flex-col items-center justify-center gap-5 bg-[var(--bg)] px-5 text-center text-[var(--text)]">
        <Logo size={32} />
        <p role="alert" className="text-[15px] text-[var(--text-secondary)]">{error}</p>
        <Link href="/" className="text-sm underline">Go to Skept</Link>
      </main>
    );
  }
  if (!share) return <div className="flex min-h-screen w-full items-center justify-center"><Spinner /></div>;

  const download = `${apiBase()}/public/shares/${token}/download`;

  return (
    <div className="app flex h-[100dvh] w-full flex-col bg-[var(--bg)] text-[var(--text)]">
      <header className="flex shrink-0 items-center gap-3 border-b border-[var(--border)] px-3 py-2 sm:px-5">
        <Link href="/" aria-label="Skept home" className="shrink-0"><Logo size={26} /></Link>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold tracking-normal">{share.title}</h1>
          <p className="flex gap-1.5 text-[12px] text-[var(--muted)]">
            <span className="truncate">{MADE_BY[share.kind]}.</span>
            <Link href={`/contact?topic=bug&shared=${encodeURIComponent(token)}`} className="shrink-0 underline hover:text-[var(--text)]">Report it</Link>
          </p>
        </div>
        {share.kind === "preview" ? (
          <Button size="sm" variant="secondary" aria-pressed={showCode} onClick={() => setShowCode((v) => !v)}>
            {showCode ? <Eye size={14} /> : <Code2 size={14} />} {showCode ? "Preview" : "Code"}
          </Button>
        ) : share.file ? (
          <a href={download} className="btn-secondary inline-flex min-h-8 items-center gap-2 rounded-xl border border-[var(--border)] px-3 py-1.5 text-xs font-medium">
            <Download size={14} /> Download
          </a>
        ) : null}
        <Link href="/login?mode=register" className="hidden sm:block">
          <Button size="sm">Try Skept</Button>
        </Link>
      </header>
      <main className="flex min-h-0 flex-1 flex-col">
        {share.kind === "chat" ? (
          <SharedChat messages={share.messages || []} />
        ) : share.kind === "preview" && share.content && share.language ? (
          showCode ? <Source text={share.content} /> : <PreviewFrame language={share.language} code={share.content} title={share.title} />
        ) : share.file ? (
          <SharedFile file={share.file} download={download} />
        ) : null}
      </main>
    </div>
  );
}

function Source({ text }: { text: string }) {
  return <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-words p-5 font-mono text-[12.5px] leading-relaxed">{text}</pre>;
}

function SharedChat({ messages }: { messages: NonNullable<PublicShare["messages"]> }) {
  const list: ChatMessage[] = useMemo(() => messages.map((m) => ({ ...m, id: String(m.id) })), [messages]);
  const builds: Build[] = useMemo(() => extractBuilds(list), [list]);
  const [buildId, setBuildId] = useState<string | null>(null);
  return (
    <div className="relative flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <CanvasContext.Provider
          value={(source) => setBuildId([...builds].reverse().find((b) => b.source.trim() === source.trim())?.id ?? null)}
        >
          <MessageList messages={list} startAtTop />
        </CanvasContext.Provider>
      </div>
      {buildId ? (
        <aside aria-label="Canvas" className="absolute inset-0 z-20 border-[var(--border)] bg-[var(--bg)] lg:static lg:w-[50%] lg:border-l">
          <CanvasPanel
            builds={builds}
            selectedId={buildId}
            onSelect={setBuildId}
            actions={<IconButton label="Close canvas" onClick={() => setBuildId(null)}><X size={15} /></IconButton>}
          />
        </aside>
      ) : null}
    </div>
  );
}

function SharedFile({ file, download }: { file: NonNullable<PublicShare["file"]>; download: string }) {
  const [image, setImage] = useState<string | null>(null);
  const isImage = /^image\/(png|jpe?g|webp|gif)$/.test(file.content_type);
  useEffect(() => {
    if (!isImage) return;
    let url: string | null = null;
    let current = true;
    fetch(download)
      .then((r) => (r.ok ? r.blob() : null))
      .then((b) => {
        if (!b || !current) return;
        url = URL.createObjectURL(b);
        setImage(url);
      })
      .catch(() => undefined);
    return () => {
      current = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [download, isImage]);

  const ext = file.name.split(".").pop()?.toLowerCase() || "";
  const language = file.text === null ? null : previewLanguage(ext, file.text);
  if (image) {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto p-5">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={image} alt={file.name} className="max-h-full max-w-full object-contain" />
      </div>
    );
  }
  if (file.text !== null && language) return <PreviewFrame language={language} code={file.text} title={file.name} />;
  if (file.text !== null && ext === "md") {
    return (
      <div className="min-h-0 flex-1 overflow-auto px-5 py-8">
        <div className="mx-auto max-w-[760px]"><MarkdownContent content={file.text} /></div>
      </div>
    );
  }
  if (file.text !== null) return <Source text={file.text} />;
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-1 px-5 text-center">
      <p className="font-semibold">{file.name}</p>
      <p className="text-sm text-[var(--muted)]">{Math.max(1, Math.round(file.size / 1024))} KB. Download it to open it.</p>
    </div>
  );
}
