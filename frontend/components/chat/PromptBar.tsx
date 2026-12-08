"use client";

import React, { useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button";

const MAX_FILES = 5;
const MAX_BYTES = 5 * 1024 * 1024;
const ALLOWED = [
  "image/",
  "text/",
  "application/pdf",
  "application/json",
];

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
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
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
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (!disabled && value.trim()) onSubmit();
    }
  };

  return (
    <div className="space-y-2">
      {files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {files.map((f, i) => (
            <div
              key={`${f.name}-${i}`}
              className="flex items-center gap-2 bg-[var(--panel)] border border-[var(--border)] rounded-md px-2 py-1 text-xs"
            >
              {f.type.startsWith("image/") ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={URL.createObjectURL(f)}
                  alt={f.name}
                  className="w-8 h-8 object-cover rounded"
                />
              ) : (
                <span className="text-[var(--muted)]">📄</span>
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
      <div className="flex items-end gap-2">
        <textarea
          ref={textareaRef}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Enter prompt... (Ctrl+Enter to send)"
          disabled={disabled}
          rows={1}
          className="flex-1 resize-none bg-[var(--panel)] border border-[var(--border)] rounded-md px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--muted)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] min-h-[40px] max-h-[240px]"
        />
        <input
          ref={fileInputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={() => fileInputRef.current?.click()}
          disabled={disabled}
        >
          Attach
        </Button>
        <div className="flex items-center gap-2 text-xs">
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={!!researchEnabled}
              onChange={(e) => onResearchToggle?.(e.target.checked)}
            />
            Research
          </label>
          <label className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={!!toolsEnabled}
              onChange={(e) => onToolsToggle?.(e.target.checked)}
            />
            Tools
          </label>
        </div>
        {running ? (
          <Button type="button" variant="danger" onClick={onStop} disabled={!onStop}>
            Stop
          </Button>
        ) : (
          <Button
            type="button"
            onClick={onSubmit}
            disabled={disabled || !value.trim()}
          >
            Send
          </Button>
        )}
      </div>
    </div>
  );
}
