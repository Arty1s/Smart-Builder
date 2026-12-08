import React from "react";
import type { LucideIcon } from "lucide-react";
import {
  Folder,
  Globe,
  Code,
  BookOpen,
  Pen,
  Database,
  Palette,
  Briefcase,
  Sparkles,
  Rocket,
  FileText,
  ImageIcon,
} from "lucide-react";

const map: Record<string, LucideIcon> = {
  Folder,
  Globe,
  Code,
  BookOpen,
  Pen,
  Database,
  Palette,
  Briefcase,
  Sparkles,
  Rocket,
};

export function IconForName(name?: string | null, fallback: string = "Folder") {
  const Cmp = (name && map[name]) || map[fallback] || Folder;
  return Cmp;
}

export function TypeIcon({ type }: { type?: string | null }) {
  const t = (type || "General").toString();
  switch (t) {
    case "Website":
    case "Application":
      return <Globe size={18} />;
    case "Coding":
      return <Code size={18} />;
    case "Research":
      return <BookOpen size={18} />;
    case "Writing":
      return <Pen size={18} />;
    case "Data analysis":
      return <Database size={18} />;
    case "Design":
      return <Palette size={18} />;
    default:
      return <Folder size={18} />;
  }
}

export { FileText, ImageIcon };