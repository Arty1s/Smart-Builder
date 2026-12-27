"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, LineChart, Mail, Megaphone, MessageSquareWarning, SlidersHorizontal } from "lucide-react";
import { useAuth } from "@/lib/auth";
import useAlerts from "@/components/admin/useAlerts";

const LINKS = [
  { href: "/admin/monitoring", label: "Monitoring", icon: Activity },
  { href: "/admin/issues", label: "Issues", icon: MessageSquareWarning },
  { href: "/admin/messages", label: "Messages", icon: Mail },
  { href: "/admin/analytics", label: "Users and costs", icon: LineChart, also: "/admin/users" },
  { href: "/admin/social", label: "Social hub", icon: Megaphone },
  { href: "/admin", label: "Setup", icon: SlidersHorizontal },
];

/** Section links shared by every internal page. */
export default function AdminNav() {
  const { user } = useAuth();
  const pathname = usePathname() || "";
  const alerts = useAlerts();
  // The social hub is a full-screen dashboard with its own navigation.
  if (!user?.is_admin || pathname.startsWith("/admin/social")) return null;
  const counts: Record<string, number> = {
    "/admin/monitoring": alerts?.open.length ?? 0,
    "/admin/issues": alerts?.open_reports ?? 0,
  };
  return (
    <nav aria-label="Internal dashboard" className="mb-6 flex gap-1 overflow-x-auto">
      {LINKS.map(({ href, label, icon: Icon, also }) => {
        const active = href === "/admin" ? pathname === href : pathname.startsWith(href) || (!!also && pathname.startsWith(also));
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`nav-item flex shrink-0 items-center gap-2 rounded-xl px-3.5 py-2 text-[13.5px] font-medium ${
              active ? "text-[var(--text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]"
            }`}
          >
            <Icon size={15} /> {label}
            {counts[href] > 0 ? (
              <span className="rounded-full bg-[var(--danger)] px-1.5 text-[11px] font-semibold leading-[18px] text-white">{counts[href]}</span>
            ) : null}
          </Link>
        );
      })}
    </nav>
  );
}
