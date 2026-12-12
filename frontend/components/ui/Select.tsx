import React from "react";

type Props = React.SelectHTMLAttributes<HTMLSelectElement> & {
  options: { value: string; label: string }[];
};

export default function Select({ options, className = "", ...props }: Props) {
  return (
    <select
      {...props}
      className={`bg-[var(--panel)] border border-[var(--border)] rounded-[10px] px-3 py-2 text-sm text-[var(--text)] hover:border-[var(--border-strong)] focus:outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent-subtle)] ${className}`}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}