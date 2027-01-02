"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";

/** For admins: switch off anyone's public page after a report. */
export default function TakeDownLink() {
  const [link, setLink] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const token = link.trim().match(/(?:\/s\/)?([\w-]{16,})\/?$/)?.[1];

  return (
    <form
      className="mt-5"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!token) return setNote("Paste the whole link of the shared page.");
        try {
          await api.delete(`/admin/shares/${token}`);
          setLink("");
          setNote("The page is switched off.");
        } catch (err) {
          setNote(err instanceof Error ? err.message : "That didn't work. Try again.");
        }
      }}
    >
      <label htmlFor="take-down" className="text-sm font-medium">Take down a shared page</label>
      <div className="mt-2 flex gap-2">
        <Input id="take-down" value={link} onChange={(e) => setLink(e.target.value)} placeholder="Link someone reported" />
        <Button type="submit" variant="secondary" disabled={!link.trim()}>Take down</Button>
      </div>
      {note ? <p role="status" className="mt-2 text-[13px] text-[var(--muted)]">{note}</p> : null}
    </form>
  );
}
