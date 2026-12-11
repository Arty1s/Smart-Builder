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
import { TypeIcon } from "./ProjectIcon";
import { fetchProjectThumbnail, relativeTime, isFavorite, isArchived } from "@/lib/projects";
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
  const type = (project.type || "General").toString();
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
        <div className="absolute right-0 top-full mt-1 z-30 w-44 rounded-[8px] border border-[var(--border)] bg-[var(--panel)] shadow-lg py-1">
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
        className="flex items-center gap-3 px-4 py-3 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="text-[var(--text-secondary)]">{typeIconMap[type] || <Folder size={18} />}</div>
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

  // Research card: text-based
  if (type === "Research") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className="flex flex-col gap-3 p-4 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 text-[var(--text-secondary)]">
            <BookOpen size={18} />
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          </div>
          {menu}
        </div>
        {project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        {excerpt && (
          <p className="text-xs text-[var(--text-secondary)] line-clamp-2 italic">“{excerpt}”</p>
        )}
        <div className="flex items-center justify-between mt-auto">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    );
  }

  // Writing card
  if (type === "Writing") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className="flex flex-col gap-3 p-4 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Pen size={18} className="text-[var(--text-secondary)]" />
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          </div>
          {menu}
        </div>
        {excerpt && <p className="text-sm text-[var(--muted)] line-clamp-3">{excerpt}</p>}
        {!excerpt && project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        <div className="flex items-center justify-between mt-auto">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    );
  }

  // Coding card
  if (type === "Coding") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className="flex flex-col gap-3 p-4 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Code size={18} className="text-[var(--text-secondary)]" />
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          </div>
          {menu}
        </div>
        {project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        <div className="flex items-center justify-between mt-auto">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    );
  }

  // Data / Design: text card (no fake thumbnails)
  if (type === "Data analysis" || type === "Design") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className="flex flex-col gap-3 p-4 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            {type === "Data analysis" ? <Database size={18} /> : <Palette size={18} />}
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          </div>
          {menu}
        </div>
        {project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        <div className="flex items-center justify-between mt-auto">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    );
  }

  // General
  if (type === "General") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className="flex flex-col gap-3 p-4 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] hover:bg-[var(--hover)] cursor-pointer"
        onClick={open}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Folder size={18} className="text-[var(--text-secondary)]" />
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          </div>
          {menu}
        </div>
        {project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        <div className="flex items-center justify-between mt-auto">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    );
  }

  // Website / Application card with thumbnail
  return (
    <div
      data-testid="project-card"
      data-project-name={project.name}
      className="flex flex-col rounded-[10px] border border-[var(--border)] bg-[var(--panel)] overflow-hidden hover:bg-[var(--hover)] cursor-pointer"
      onClick={open}
    >
      <div className="relative w-full aspect-[16/9] bg-[var(--bg)] border-b border-[var(--border)]">
        {thumbStatus === "loading" && (
          <div className="absolute inset-0 animate-pulse bg-[var(--hover)]" />
        )}
        {thumbStatus === "loaded" && thumbUrl && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={thumbUrl} alt={project.name} className="absolute inset-0 w-full h-full object-cover" />
        )}
        {thumbStatus === "missing" && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-[var(--muted)]">
            <Globe size={28} />
            <span className="text-xs">No preview yet</span>
          </div>
        )}
      </div>
      <div className="p-4 flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
          {menu}
        </div>
        {project.description && (
          <p className="text-sm text-[var(--muted)] line-clamp-2">{project.description}</p>
        )}
        <div className="flex items-center justify-between mt-1">
          <ProjectTypeChip type={type} />
          <span className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</span>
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
      className={`w-full flex items-center gap-2 px-3 py-1.5 text-sm text-left hover:bg-[var(--hover)] ${
        danger ? "text-red-400" : "text-[var(--text)]"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}