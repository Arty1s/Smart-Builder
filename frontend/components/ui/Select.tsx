import React from "react";

type Props = React.SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[] };

export default function Select({ options, className = "", ...props }: Props) {
  return (
    <select
      {...props}
      className={`bg-gray-800 border border-gray-700 rounded-md px-3 py-2 text-sm text-gray-100 focus:outline-none focus:ring-2 focus:ring-indigo-600 ${className}`}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}