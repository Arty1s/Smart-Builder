import React from "react";

/** Consistent title row for app pages: eyebrow, title, description, actions. */
export default function PageHeader({
  title,
  description,
  eyebrow,
  icon,
  actions,
  tone = "blue",
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  eyebrow?: string;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  tone?: "blue" | "cyan" | "violet" | "pink" | "amber" | "green";
}) {
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex min-w-0 items-start gap-3.5">
        {icon ? (
          <div className={`chip-icon tone-${tone} mt-0.5 h-11 w-11 rounded-2xl`}>
            {icon}
          </div>
        ) : null}
        <div className="min-w-0">
          {eyebrow ? <div className="eyebrow mb-1">{eyebrow}</div> : null}
          <h1 className="text-[28px] font-semibold leading-tight tracking-[-0.03em] text-[var(--text)]">{title}</h1>
          {description ? (
            <p className="mt-1.5 max-w-2xl text-[14px] text-[var(--text-secondary)]">{description}</p>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
