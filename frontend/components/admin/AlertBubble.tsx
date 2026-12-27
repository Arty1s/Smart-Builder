"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BellRing } from "lucide-react";
import useAlerts from "@/components/admin/useAlerts";

/** Tells an admin about new alerts anywhere in the app. The internal pages show them in full instead. */
export default function AlertBubble() {
  const pathname = usePathname() || "";
  const alerts = useAlerts();
  const fresh = alerts?.open?.filter((a) => !a.acknowledged_at) ?? [];
  if (fresh.length === 0 || pathname.startsWith("/admin")) return null;
  const critical = fresh.some((a) => a.severity === "critical");
  return (
    <Link
      href="/admin/monitoring"
      role="status"
      className={`fixed right-4 top-16 z-40 flex max-w-[min(360px,calc(100vw-2rem))] items-center gap-2.5 rounded-xl border bg-[var(--panel)] px-3.5 py-2.5 text-[13px] font-medium text-[var(--text)] shadow-[var(--shadow-md)] hover:bg-[var(--panel-2)] md:top-4 ${
        critical ? "border-[var(--danger)]" : "border-[var(--warning)]"
      }`}
    >
      <BellRing size={16} className={`shrink-0 ${critical ? "text-[var(--danger)]" : "text-[var(--warning)]"}`} />
      <span className="min-w-0">{fresh[0].title}{fresh.length > 1 ? ` (+${fresh.length - 1} more)` : ""}</span>
    </Link>
  );
}
