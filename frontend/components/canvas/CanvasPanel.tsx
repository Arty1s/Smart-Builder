"use client";

import { useEffect, useRef, useState } from "react";
import { Code2, Download, Eye, Monitor, PanelTop, RefreshCw, RotateCcw, Share2, Smartphone, Tablet } from "lucide-react";
import Button from "@/components/ui/Button";
import IconButton from "@/components/ui/IconButton";
import PreviewFrame from "@/components/canvas/PreviewFrame";
import ShareLinkDialog from "@/components/share/ShareLinkDialog";
import { downloadBuild, type Build } from "@/lib/canvas";

const SIZES = [
  { id: "desktop", label: "Desktop size", width: "100%", Icon: Monitor },
  { id: "tablet", label: "Tablet size", width: "768px", Icon: Tablet },
  { id: "phone", label: "Phone size", width: "390px", Icon: Smartphone },
] as const;

export default function CanvasPanel({
  builds,
  selectedId,
  onSelect,
  share,
  actions,
}: {
  builds: Build[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Where a shared preview belongs. Leave out when this person can't share. */
  share?: { conversationId?: number | null; projectId?: number | null };
  actions?: React.ReactNode;
}) {
  const [mode, setMode] = useState<"preview" | "code">("preview");
  const [size, setSize] = useState<(typeof SIZES)[number]["id"]>("desktop");
  const [run, setRun] = useState(0);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [sharing, setSharing] = useState(false);
  /** The preview follows typing with a short pause, so it doesn't restart on every key. */
  const [shown, setShown] = useState("");

  const build = builds.find((b) => b.id === selectedId) ?? builds[builds.length - 1] ?? null;
  const code = build ? edits[build.id] ?? build.code : "";
  const edited = !!build && code !== build.code;
  const shownFor = useRef<string | null>(null);

  useEffect(() => {
    const key = build?.id ?? null;
    if (shownFor.current !== key) {
      shownFor.current = key;
      setShown(code);
      return;
    }
    const t = setTimeout(() => setShown(code), 350);
    return () => clearTimeout(t);
  }, [build?.id, code]);

  if (!build) {
    return (
      <div className="flex h-full flex-col">
        {actions ? <div className="flex justify-end p-2">{actions}</div> : null}
        <div className="flex flex-1 flex-col items-center justify-center px-8 pb-16 text-center">
          <PanelTop size={22} className="text-[var(--muted)]" aria-hidden="true" />
          <p className="mt-3 text-sm font-semibold">Nothing to preview yet</p>
          <p className="mt-1 max-w-[30ch] text-[13px] text-[var(--muted)]">
            Ask for a web page, a graphic or a React component and it runs here.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-1 border-b border-[var(--border)] px-2 py-1.5">
        {builds.length > 1 ? (
          <select
            aria-label="Version"
            value={build.id}
            onChange={(e) => onSelect(e.target.value)}
            className="min-w-0 max-w-[40%] truncate rounded-lg border border-[var(--border)] bg-[var(--panel)] px-2 py-1 text-[13px] text-[var(--text)]"
          >
            {builds.map((b, i) => (
              <option key={b.id} value={b.id}>{`${i + 1}. ${b.title}`}</option>
            ))}
          </select>
        ) : (
          <span className="min-w-0 max-w-[40%] truncate px-2 text-[13px] font-medium">{build.title}</span>
        )}
        <div className="ml-auto flex items-center gap-0.5">
          {mode === "preview" ? (
            <>
              <span className="hidden items-center sm:flex">
                {SIZES.map((s) => (
                  <IconButton key={s.id} label={s.label} active={size === s.id} onClick={() => setSize(s.id)}>
                    <s.Icon size={15} />
                  </IconButton>
                ))}
              </span>
              <IconButton label="Restart the preview" onClick={() => setRun((n) => n + 1)}>
                <RefreshCw size={15} />
              </IconButton>
            </>
          ) : edited ? (
            <IconButton
              label="Undo my edits"
              onClick={() => setEdits(({ [build.id]: _gone, ...rest }) => rest)}
            >
              <RotateCcw size={15} />
            </IconButton>
          ) : null}
          <IconButton label="Download the code" onClick={() => downloadBuild(build.title, build.language, code)}>
            <Download size={15} />
          </IconButton>
          <Button size="sm" variant="ghost" aria-pressed={mode === "code"} onClick={() => setMode(mode === "code" ? "preview" : "code")}>
            {mode === "code" ? <Eye size={14} /> : <Code2 size={14} />}
            {mode === "code" ? "Preview" : "Code"}
          </Button>
          {share ? (
            <Button size="sm" variant="secondary" onClick={() => setSharing(true)}>
              <Share2 size={14} /> Share
            </Button>
          ) : null}
          {actions}
        </div>
      </div>

      {mode === "code" ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <textarea
            aria-label="Code"
            spellCheck={false}
            value={code}
            onChange={(e) => setEdits((prev) => ({ ...prev, [build.id]: e.target.value }))}
            className="min-h-0 flex-1 resize-none bg-[var(--panel)] p-4 font-mono text-[12.5px] leading-relaxed text-[var(--text)] focus:outline-none"
          />
          {edited ? (
            <p className="border-t border-[var(--border)] px-3 py-2 text-[12.5px] text-[var(--muted)]">
              Your edits stay on this screen only. Download or share to keep them.
            </p>
          ) : null}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 justify-center overflow-auto bg-[var(--panel-2)]">
          <div className="h-full min-h-[320px] max-w-full" style={{ width: SIZES.find((s) => s.id === size)!.width }}>
            <PreviewFrame key={`${build.id}-${run}`} language={build.language} code={shown || code} title={build.title} />
          </div>
        </div>
      )}

      {share ? (
        <ShareLinkDialog
          open={sharing}
          onClose={() => setSharing(false)}
          target={{
            kind: "preview",
            title: build.title,
            content: code,
            language: build.language,
            conversation_id: share.conversationId ?? undefined,
            project_id: share.projectId ?? undefined,
          }}
        />
      ) : null}
    </div>
  );
}
