"use client";

import React, { useEffect, useRef, useState } from "react";
import { readBrief } from "@/lib/brief";
import RoutingSelect from "@/components/chat/RoutingSelect";
import { ArrowUp, Globe, Loader2, Paperclip, Square, Wrench } from "lucide-react";

const MAX_FILES = 5;
const MAX_BYTES = 5 * 1024 * 1024;
const ALLOWED = ["image/", "text/", "application/pdf", "application/json"];

function isAllowed(file: File): boolean {
  return ALLOWED.some((t) => file.type.startsWith(t) || file.type === t);
}

export default function PromptBar({
  value,
  onChange,
  onSubmit,
  disabled,
  running,
  onStop,
  attachments,
  onAttachmentsChange,
  attachmentErrors,
  onAttachmentErrors,
  researchEnabled,
  onResearchToggle,
  toolsEnabled,
  onToolsToggle,
  routingPolicy,
  manualModel,
  onRoutingPolicy,
  onManualModel,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  disabled?: boolean;
  running?: boolean;
  onStop?: () => void;
  attachments?: File[];
  onAttachmentsChange?: (files: File[]) => void;
  attachmentErrors?: string[];
  onAttachmentErrors?: (errs: string[]) => void;
  researchEnabled?: boolean;
  onResearchToggle?: (v: boolean) => void;
  toolsEnabled?: boolean;
  onToolsToggle?: (v: boolean) => void;
  routingPolicy?: string;
  manualModel?: string;
  onRoutingPolicy?: (v: string) => void;
  onManualModel?: (v: string) => void;
  placeholder?: string;
}) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [internalAttachments, setInternalAttachments] = useState<File[]>([]);
  const [internalErrors, setInternalErrors] = useState<string[]>([]);

  const files = attachments ?? internalAttachments;
  const errors = attachmentErrors ?? internalErrors;
  const setFiles = onAttachmentsChange ?? setInternalAttachments;
  const setErrors = onAttachmentErrors ?? setInternalErrors;

  const setAttachments = (next: File[]) => setFiles(next);

  const resize = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(Math.max(el.scrollHeight, 84), 240)}px`;
  };

  useEffect(() => {
    resize();
  }, [value]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !e.ctrlKey && !e.metaKey) {
        const target = e.target as HTMLElement | null;
        const tag = target?.tagName?.toLowerCase();
        if (tag !== "input" && tag !== "textarea" && tag !== "select") {
          e.preventDefault();
          textareaRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const handleFiles = (list: FileList | null) => {
    if (!list) return;
    const errs: string[] = [];
    const valid: File[] = [];
    const current = [...files];
    for (const f of Array.from(list)) {
      if (current.length + valid.length >= MAX_FILES) {
        errs.push(`Too many attachments (max ${MAX_FILES})`);
        continue;
      }
      if (f.size > MAX_BYTES) {
        errs.push(`${f.name} exceeds 5MB`);
        continue;
      }
      if (!isAllowed(f)) {
        errs.push(`${f.name} type not allowed`);
        continue;
      }
      valid.push(f);
    }
    setAttachments([...current, ...valid]);
    setErrors(errs);
  };

  const removeFile = (idx: number) => {
    setAttachments(files.filter((_, i) => i !== idx));
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!disabled && !running && value.trim()) onSubmit();
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (!disabled && !running && value.trim()) onSubmit();
    }
  };

  const brief = readBrief(value);
  const canSend = !disabled && !running && !!value.trim();

  return (
    <div className="space-y-2">
      {files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {files.map((f, i) => (
            <div
              key={`${f.name}-${i}`}
              className="flex items-center gap-2 bg-[var(--panel)] border border-[var(--border)] rounded-xl px-2 py-1 text-xs"
            >
              {f.type.startsWith("image/") ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={URL.createObjectURL(f)} alt={f.name} className="w-8 h-8 object-cover rounded" />
              ) : (
                <Paperclip size={14} className="text-[var(--muted)]" />
              )}
              <span className="truncate max-w-[120px]">{f.name}</span>
              <button
                type="button"
                onClick={() => removeFile(i)}
                className="text-[var(--muted)] hover:text-[var(--text)]"
                aria-label={`Remove ${f.name}`}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}
      {errors.length > 0 && (
        <div className="text-xs text-red-400 space-y-1">
          {errors.map((e, i) => (
            <div key={i}>{e}</div>
          ))}
        </div>
      )}
      <div data-brief={running ? 0 : brief.score} className="composer rounded-2xl border border-[var(--border-strong)] bg-[var(--composer)] p-3">
        <label htmlFor="skept-composer" className="sr-only">Message</label>
        <textarea
          id="skept-composer"
          ref={textareaRef}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder || "Ask anything..."}
          disabled={disabled}
          rows={3}
          className="block w-full resize-none border-0 bg-transparent px-2 pt-1 text-[16px] leading-relaxed text-[var(--text)] outline-none placeholder:text-[var(--muted)] min-h-[84px] max-h-[240px] focus-visible:outline-none"
        />
        <div className="mt-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <ToggleChip
              active={!!researchEnabled}
              disabled={disabled}
              onClick={() => onResearchToggle?.(!researchEnabled)}
              icon={<Globe size={15} />}
              label="Research"
            />
            <ToggleChip
              active={!!toolsEnabled}
              disabled={disabled}
              onClick={() => onToolsToggle?.(!toolsEnabled)}
              icon={<Wrench size={15} />}
              label="Tools"
            />
          </div>
          <div className="flex items-center gap-2">
            <RoutingSelect
              value={routingPolicy}
              manualModel={manualModel}
              onChange={onRoutingPolicy}
              onManualModel={onManualModel}
              compact
            />
            {running ? (
              <button
                type="button"
                onClick={onStop}
                disabled={!onStop}
                aria-label="Stop"
                className="inline-flex h-10 items-center gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 text-sm font-medium text-red-500 hover:bg-red-500/20"
              >
                <Square size={14} className="fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={onSubmit}
                disabled={!canSend}
                aria-label="Send"
                title="Send (Enter)"
                className={`press inline-flex h-10 items-center justify-center gap-2 rounded-xl px-4 text-[14px] font-semibold ${
                  canSend
                    ? "btn-primary btn-ready text-[var(--on-accent)]"
                    : "cursor-not-allowed bg-[rgba(255,255,255,0.16)] text-[var(--muted)]"
                }`}
              >
                Build {disabled ? <Loader2 size={17} className="animate-spin" /> : <ArrowUp size={17} strokeWidth={2.5} />}
              </button>
            )}
          </div>
        </div>
      </div>
      {brief.score > 0 && !running ? (
        <div className="relative flex min-h-[20px] flex-wrap items-center gap-x-3 gap-y-0.5 px-2 text-[12.5px]" aria-live="polite">
          <span className="flex gap-1" aria-hidden="true">
            {[1, 2, 3, 4].map((n) => <span key={n} className={`brief-bar ${n <= brief.score ? "is-on" : ""}`} />)}
          </span>
          <span className="shrink-0 font-semibold text-[var(--text)]">{brief.label}</span>
          {brief.hint ? <span className="text-[var(--text-secondary)]">{brief.hint}</span> : null}
        </div>
      ) : null}
      <p className={`relative hidden px-1 text-center text-[11.5px] text-[var(--text-secondary)] ${brief.score > 0 && !running ? "" : "sm:block"}`}>
        <span className="kbd">Enter</span> to send · <span className="kbd">Shift</span> + <span className="kbd">Enter</span> for a new line · <span className="kbd">/</span> to focus
      </p>
    </div>
  );
}
function ToggleChip({
  active,
  disabled,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={active}
      className={`inline-flex h-9 items-center gap-1.5 rounded-xl border px-3 text-[13px] font-medium transition-colors ${
        active
          ? "border-[var(--accent-ring)] bg-[var(--accent-subtle)] text-[var(--accent-text)]"
          : "border-[var(--border)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
      }`}
    >
      {icon}
      <span className="hidden sm:inline">{label}</span>
    </button>
  );
}
