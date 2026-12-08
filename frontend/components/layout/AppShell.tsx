"use client";

import { usePathname } from "next/navigation";
import React from "react";
import Sidebar from "@/components/layout/Sidebar";
import MainColumn from "@/components/layout/MainColumn";

const PUBLIC_PREFIXES = ["/", "/pricing", "/faq", "/login"];

function isPublicPath(pathname: string): boolean {
  if (pathname === "/") return true;
  return PUBLIC_PREFIXES.some((p) => p !== "/" && (pathname === p || pathname.startsWith(p + "/")));
}

export function isPublicRoute(pathname: string | null | undefined): boolean {
  return isPublicPath(pathname || "/");
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const publicRoute = isPublicRoute(pathname);

  if (publicRoute) {
    // Bare marketing shell: no Sidebar, no authed fetches, no MainColumn centering.
    return <>{children}</>;
  }

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[var(--bg)]">
      <Sidebar />
      <MainColumn>{children}</MainColumn>
    </div>
  );
}
