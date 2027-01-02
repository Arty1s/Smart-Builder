import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Menu from "@/components/ui/Menu";
import { PROJECT_SECTIONS } from "./ProjectSettings";
import Link from "next/link";
import {
  Share2,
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
  const isWeb = type === "Website" || type === "Application";
  const [thumbStatus, setThumbStatus] = useState<"loading" | "loaded" | "missing">("loading");
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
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

  const fav = isFavorite(project);
  const archived = isArchived(project);

  const open = () => router.push(`/projects/${project.id}`);

  const isOwner = (project.role ?? "owner") === "owner";
  const canEdit = project.role !== "viewer";
  const settings = (section: string) => router.push(`/projects/${project.id}?settings=${section}`);
  const sharedNote = isOwner
    ? project.member_count
      ? `${project.member_count + 1} people`
      : null
    : `Shared by ${project.owner_name || "someone"}`;

  const menu = (
    <Menu
      label="More actions"
      items={[
        { label: "Open", icon: <FolderOpen size={14} />, onClick: open },
        isOwner && { label: "Share", icon: <Share2 size={14} />, onClick: () => settings("people") },
        "divider",
        ...PROJECT_SECTIONS.filter((s) => !(isOwner && s.id === "people")).map(({ id, label, Icon }) => ({
          label,
          icon: <Icon size={14} />,
          onClick: () => settings(id),
        })),
        "divider",
        canEdit && { label: "Rename", icon: <Pencil size={14} />, onClick: () => onRename?.(project) },
        canEdit && { label: "Edit description", icon: <Pencil size={14} />, onClick: () => onEditDescription?.(project) },
        isOwner && {
          label: fav ? "Unfavorite" : "Favorite",
          icon: <Star size={14} className={fav ? "fill-current" : ""} />,
          onClick: () => onToggleFavorite?.(project),
        },
        isOwner && { label: "Duplicate", icon: <Copy size={14} />, onClick: () => onDuplicate?.(project) },
        isOwner && { label: archived ? "Unarchive" : "Archive", icon: <Archive size={14} />, onClick: () => onToggleArchive?.(project) },
        isOwner && { label: "Delete", icon: <Trash2 size={14} />, danger: true, onClick: () => onDelete?.(project) },
      ]}
    />
  );

  if (view === "list") {
    return (
      <div
        data-testid="project-card"
        data-project-name={project.name}
        className={`card flex cursor-pointer items-center gap-3 px-4 py-3 has-[[role=menu]]:z-20`}
        onClick={open}
      >
        <div className={`chip-icon h-10 w-10 rounded-xl`}>{typeIconMap[type] || <Folder size={18} />}</div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-medium text-[var(--text)] truncate">{project.name}</span>
            <ProjectTypeChip type={type} />
            {archived && <span className="text-[10px] text-[var(--muted)]">Archived</span>}
          </div>
          {project.description && <div className="text-xs text-[var(--muted)] truncate">{project.description}</div>}
        </div>
        {sharedNote ? <div className="hidden text-xs text-[var(--muted)] sm:block">{sharedNote}</div> : null}
        <div className="text-xs text-[var(--muted)]">{relativeTime(project.updated_at || project.created_at)}</div>
        {menu}
      </div>
    );
  }

  return (
    <div
      data-testid="project-card"
      data-project-name={project.name}
      className={`card tile-press flex cursor-pointer flex-col has-[[role=menu]]:z-20`}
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
          <span className="truncate">{[archived ? `${type}, archived` : type, sharedNote].filter(Boolean).join(", ")}</span>
          <span>{relativeTime(project.updated_at || project.created_at)}</span>
        </div>
      </div>
    </div>
  );
}
