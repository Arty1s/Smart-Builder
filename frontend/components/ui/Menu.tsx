"use client";

import React, { useEffect, useRef, useState } from "react";
import { MoreHorizontal } from "lucide-react";
import IconButton from "@/components/ui/IconButton";

export type MenuEntry =
  | { label: string; icon?: React.ReactNode; onClick: () => void; danger?: boolean }
  | "divider"
  | null
  | false;

/** The three-dot menu. */
export default function Menu({ label, items, align = "right" }: { label: string; items: MenuEntry[]; align?: "left" | "right" }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative" onClick={(e) => e.stopPropagation()}>
      <IconButton label={label} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <MoreHorizontal size={16} />
      </IconButton>
      {open ? (
        <div
          role="menu"
          className={`absolute top-full z-40 mt-1 w-52 rounded-xl border border-[var(--border-strong)] bg-[var(--panel)] p-1 shadow-[var(--shadow-lg)] ${
            align === "right" ? "right-0" : "left-0"
          }`}
        >
          {items.map((item, i) =>
            !item ? null : item === "divider" ? (
              <div key={i} className="mx-2 my-1 h-px bg-[var(--border)]" role="separator" />
            ) : (
              <button
                key={item.label}
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  item.onClick();
                }}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-1.5 text-left text-sm hover:bg-[var(--hover)] ${
                  item.danger ? "text-[var(--danger)]" : "text-[var(--text)]"
                }`}
              >
                {item.icon}
                {item.label}
              </button>
            )
          )}
        </div>
      ) : null}
    </div>
  );
}
