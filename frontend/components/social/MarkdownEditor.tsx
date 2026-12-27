"use client";

import React, { useRef, useState } from "react";
import { ImagePlus, Loader2 } from "lucide-react";
import Button from "@/components/ui/Button";
import ArticleBody from "@/components/site/ArticleBody";
import { errorText, social } from "@/lib/social";
import "@/app/site.css";

/** Markdown text with image uploads and a preview. */
export default function MarkdownEditor({
  value,
  onChange,
  label,
  onError,
}: {
  value: string;
  onChange: (text: string) => void;
  label: string;
  onError: (message: string) => void;
}) {
  const [preview, setPreview] = useState(false);
  const [uploading, setUploading] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const latest = useRef(value);
  latest.current = value;

  const addImage = async (f: File | undefined) => {
    if (!f) return;
    setUploading(true);
    try {
      const { id } = await social.upload(f);
      const at = box.current?.selectionStart ?? latest.current.length;
      const alt = f.name.replace(/\.[^.]+$/, "").replace(/[[\]]/g, "");
      onChange(`${latest.current.slice(0, at)}\n\n![${alt}](media:${id})\n\n${latest.current.slice(at)}`);
    } catch (e) {
      onError(errorText(e));
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="surface overflow-hidden">
      <div className="flex items-center gap-1 border-b border-[var(--border)] px-2 py-1.5">
        {[false, true].map((p) => (
          <Button key={String(p)} type="button" size="sm" variant={preview === p ? "secondary" : "ghost"} aria-pressed={preview === p} onClick={() => setPreview(p)}>
            {p ? "Preview" : "Write"}
          </Button>
        ))}
        <Button type="button" size="sm" variant="ghost" className="ml-auto" disabled={uploading || preview} onClick={() => file.current?.click()}>
          {uploading ? <Loader2 size={15} className="animate-spin" /> : <ImagePlus size={15} />} Add image
        </Button>
        <input
          ref={file}
          type="file"
          hidden
          accept="image/jpeg,image/png,image/gif,image/webp"
          onChange={(e) => {
            void addImage(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </div>
      {preview ? (
        <div className="sx-article !max-w-none min-h-[380px] px-5 py-4">
          <div className="sx-prose !mt-0">
            <ArticleBody body={value || "Nothing written yet."} mediaBase={social.mediaUrl("")} />
          </div>
        </div>
      ) : (
        <textarea
          ref={box}
          aria-label={label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          rows={17}
          placeholder={"Write here.\n\n## A heading\n- A list item\n**Bold**, and [a link](https://example.com)"}
          className="block w-full resize-y bg-transparent px-5 py-4 text-[15.5px] leading-relaxed placeholder:text-[var(--muted)] focus:outline-none"
        />
      )}
    </div>
  );
}
