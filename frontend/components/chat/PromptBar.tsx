"use client";

import React, { useEffect, useRef, useState } from "react";
import RoutingSelect from "@/components/chat/RoutingSelect";
import { Loader2, Paperclip, Plus, Search, Send, Square, Wrench } from "lucide-react";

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
    el.style.height = `${Math.min(Math.max(el.scrollHeight, 120), 240)}px`;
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
      <div className="rounded-3xl border border-[var(--border)] bg-[var(--composer)] px-5 py-4 shadow-sm">
        <textarea
          ref={textareaRef}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder || "Ask anything..."}
          disabled={disabled}
          rows={4}
          className="w-full resize-none bg-transparent border-0 outline-none text-[16px] text-[var(--text)] placeholder:text-[var(--muted)] min-h-[120px] max-h-[240px]"
        />
        <div className="mt-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled
              title="Attachments coming soon"
              className="p-2 rounded-xl text-[var(--muted)] opacity-60 cursor-not-allowed"
              aria-label="Add"
            >
              <Plus size={18} />
            </button>
            <button
              type="button"
              disabled
              title="Attachments coming soon"
              className="p-2 rounded-xl text-[var(--muted)] opacity-60 cursor-not-allowed"
              aria-label="Attach"
            >
              <Paperclip size={18} />
            </button>
            <button
              type="button"
              onClick={() => onResearchToggle?.(!researchEnabled)}
              disabled={disabled}
              className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-sm transition-colors ${
                researchEnabled
                  ? "bg-[var(--accent-subtle)] text-[var(--accent)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--hover)]"
              }`}
            >
              <Search size={16} />
              <span className="hidden sm:inline">Research</span>
            </button>
            <button
              type="button"
              onClick={() => onToolsToggle?.(!toolsEnabled)}
              disabled={disabled}
              className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-sm transition-colors ${
                toolsEnabled
                  ? "bg-[var(--accent-subtle)] text-[var(--accent)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--hover)]"
              }`}
            >
              <Wrench size={16} />
              <span className="hidden sm:inline">Tools</span>
            </button>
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
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-red-500/10 text-red-400 border border-red-500/30 hover:bg-red-500/20 transition-colors"
              >
                <Square size={16} />
                Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={onSubmit}
                disabled={!canSend}
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-white transition-colors ${
                  canSend ? "bg-[var(--accent)] hover:bg-[var(--accent-hover)]" : "bg-[var(--muted)] opacity-60 cursor-not-allowed"
                }`}
              >
                {disabled ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
                Send
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}