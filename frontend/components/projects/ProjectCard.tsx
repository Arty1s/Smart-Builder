import React, { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  MoreHorizontal,
  Star,
  Pencil,
  Copy,
  Archive,
  Trash2,
  FolderOpen,
  Globe,
  Code,
  BookOpen,
  Pen,
  Database,
  Palette,
  Folder,
} from "lucide-react";
import ProjectTypeChip from "./ProjectTypeChip";
import { projectType, fetchProjectThumbnail, relativeTime, isFavorite, isArchived } from "@/lib/projects";
import type { Project } from "@/lib/types";

type Props = {
  project: Project;
  excerpt?: string | null;
  onToggleFavorite?: (p: Project) => void;
  onToggleArchive?: (p: Project) => void;
  onRename?: (p: Project) => void;
  onEditDescription?: (p: Project) => void;
  onDuplicate?: (p: Project) => void;
  onDelete?: (p: Project) => void;
  view?: "grid" | "list";
};

const typeIconMap: Record<string, React.ReactNode> = {
  General: <Folder size={18} />,
  Website: <Globe size={18} />,
  Application: <Globe size={18} />,
  Coding: <Code size={18} />,
  Research: <BookOpen size={18} />,
  Writing: <Pen size={18} />,
  "Data analysis": <Database size={18} />,
  Design: <Palette size={18} />,
};

/** Each project type owns a hue, shared with the project page header. */
export const PROJECT_TONE: Record<string, string> = {
  General: "slate",
  Website: "blue",
  Application: "blue",
  Coding: "cyan",
  Research: "green",
  Writing: "pink",
  "Data analysis": "amber",
  Design: "violet",
};

export default function ProjectCard({
  project,
  excerpt,
  onToggleFavorite,
  onToggleArchive,
  onRename,
  onEditDescription,
  onDuplicate,
  onDelete,
  view = "grid",
}: Props) {
  const router = useRouter();
  const type = projectType(project);
  const tone = PROJECT_TONE[type];
  const isWeb = type === "Website" || type === "Application";
  const [thumbStatus, setThumbStatus] = useState<"loading" | "loaded" | "missing">("loading");
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!isWeb) return;
    let cancelled = false;
    setThumbStatus("loading");
    fetchProjectThumbnail(project.id).then((url) => {
      if (cancelled) {
        if (url) URL.revokeObjectURL(url);
        return;
      }
      if (url) {
        setThumbUrl(url);
        setThumbStatus("loaded");
      } else {
        setThumbStatus("missing");
      }
    });
    return () => {
      cancelled = true;
      if (thumbUrl) URL.revokeObjectURL(thumbUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id, isWeb]);

  useEffect(() => {
    if (!menuOpen) return;
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    const keyHandler = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", handler);
    document.addEventListener("keydown", keyHandler);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("keydown", keyHandler);
    };
  }, [menuOpen]);

  const fav = isFavorite(project);
  const archived = isArchived(project);

  const open = () => router.push(`/projects/${project.id}`);

  const menu = (
    <div ref={menuRef} className="relative">
      <button
        type="button"
        aria-label="More actions"
        onClick={(e) => {
          e.stopPropagation();
          setMenuOpen((v) => !v);
        }}
        className="p-1.5 rounded-md text-[var(--muted)] hover:text-[var(--text)] hover:bg-[var(--hover)]"
      >
        <MoreHorizontal size={16} />
      </button>
      {menuOpen && (
        <div className="absolute right-0 top-full mt-1 z-30 w-44 rounded-xl border border-[var(--border-strong)] bg-[var(--panel)] p-1 shadow-[var(--shadow-lg)]">
          <MenuItem icon={<FolderOpen size={14} />} label="Open" onClick={() => { setMenuOpen(false); open(); }} />
          <MenuItem icon={<Pencil size={14} />} label="Rename" onClick={() => { setMenuOpen(false); onRename?.(project); }} />
          <MenuItem icon={<Pencil size={14} />} label="Edit description" onClick={() => { setMenuOpen(false); onEditDescription?.(project); }} />
          <MenuItem icon={<Star size={14} className={fav ? "fill-[var(--accent)] text-[var(--accent)]" : ""} />} label={fav ? "Unfavorite" : "Favorite"} onClick={() => { setMenuOpen(false); onToggleFavorite?.(project); }} />
          <MenuItem icon={<Copy size={14} />} label="Duplicate" onClick={() => { setMenuOpen(false); onDuplicate?.(project); }} />
          <MenuItem icon={<Archive size={14} />} label={archived ? "Unarchive" : "Archive"} onClick={() => { setMenuOpen(false); onToggleArchive?.(project); }} />
          <MenuItem icon={<Trash2 size={14} />} label="Delete" danger onClick={() => { setMenuOpen(false); onDelete?.(project); }} />
        </div>
      )}
    </div>
  );

  if (view === "list") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className={`card flex cursor-pointer items-center gap-3 px-4 py-3 ${menuOpen ? "z-20" : ""}`}
        onClick={open}
      >
        <div className={`chip-icon tone-${tone} h-10 w-10 rounded-xl`}>{typeIconMap[type] || <Folder size={18} />}</div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
            <ProjectTypeChip type={type} />
            {archived && <span className="text-[10px] text-[var(--muted)]">Archived</span>}
          </div>
          {project.description && <div className="text-xs text-[var(--muted)] truncate">{project.description}</div>}
        </div>
        <div className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</div>
        {menu}
      </div>
    );
  }

  return (
    <div
      data-testid="project-card"
      data-project-name={project.name}
      className={`card tile-press tone-${tone} flex cursor-pointer flex-col ${menuOpen ? "z-20" : ""}`}
      onClick={open}
    >
      <div className="cover relative aspect-[16/7] w-full rounded-t-[17px]">
        {isWeb && thumbStatus === "loading" && <div className="absolute inset-0 animate-pulse bg-[rgba(255,255,255,0.06)]" />}
        {isWeb && thumbStatus === "loaded" && thumbUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={thumbUrl} alt={project.name} className="absolute inset-0 h-full w-full object-cover" />
        ) : (
          <span className="absolute bottom-4 left-4 text-white drop-shadow-[0_2px_8px_rgba(0,0,0,0.35)] [&_svg]:h-8 [&_svg]:w-8" aria-hidden="true">
            {typeIconMap[type] || <Folder />}
          </span>
        )}
        {fav && <Star size={16} className="absolute right-4 top-4 fill-white text-white" aria-label="Favorite" />}
      </div>
      <div className="flex flex-1 flex-col gap-1.5 p-4">
        <div className="flex items-start justify-between gap-2">
          <Link
            href={`/projects/${project.id}`}
            onClick={(e) => e.stopPropagation()}
            className="min-w-0 truncate pt-0.5 text-[15px] font-semibold text-[var(--text)]"
          >
            {project.name}
          </Link>
          {menu}
        </div>
        {type === "Writing" && excerpt ? (
          <p className="line-clamp-2 text-[13.5px] leading-snug text-[var(--text-secondary)]">{excerpt}</p>
        ) : project.description ? (
          <p className="line-clamp-2 text-[13.5px] leading-snug text-[var(--text-secondary)]">{project.description}</p>
        ) : null}
        <div className="mt-auto flex items-center justify-between pt-3 text-[12.5px] text-[var(--muted)]">
          <span>{archived ? `${type}, archived` : type}</span>
          <span>{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    </div>
  );
}

function MenuItem({
  icon,
  label,
  onClick,
  danger,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      className={`w-full flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm text-left hover:bg-[var(--hover)] ${
        danger ? "text-red-400" : "text-[var(--text)]"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}