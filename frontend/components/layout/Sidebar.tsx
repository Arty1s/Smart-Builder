"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/chat", label: "Chat" },
  { href: "/projects", label: "Projects" },
  { href: "/models", label: "Models" },
  { href: "/reports/monthly", label: "Monthly Report" },
  { href: "/admin", label: "Admin" },
  { href: "/settings", label: "Settings" },
];

export default function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="w-56 shrink-0 border-r border-gray-800 p-4 space-y-2">
      <div className="text-lg font-semibold mb-4">Orchestrator</div>
      {links.map((l) => {
        const active = pathname === l.href || pathname.startsWith(l.href + "/");
        return (
          <Link
            key={l.href}
            href={l.href}
            className={`block px-3 py-2 rounded-md text-sm ${active ? "bg-gray-800 text-white" : "text-gray-400 hover:text-white hover:bg-gray-800/50"}`}
          >
            {l.label}
          </Link>
        );
      })}
    </aside>
  );
}
