"use client";

import { usePathname } from "next/navigation";
import React, { Suspense, useCallback, useEffect, useState } from "react";
import { Menu, X } from "lucide-react";
import Sidebar from "@/components/layout/Sidebar";
import MainColumn from "@/components/layout/MainColumn";
import Logo from "@/components/brand/Logo";

const PUBLIC_PREFIXES = ["/", "/pricing", "/faq", "/login", "/terms", "/privacy"];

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
  const [mobileOpen, setMobileOpen] = useState(false);
  const closeRef = React.useRef<HTMLButtonElement | null>(null);

  const close = useCallback(() => setMobileOpen(false), []);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileOpen, close]);

  if (publicRoute) {
    // Bare marketing shell: no Sidebar, no authed fetches, no MainColumn centering.
    return <div className="w-full min-w-0">{children}</div>;
  }

  if (pathname.startsWith("/admin/social")) {
    // The social hub is its own dashboard with its own navigation.
    return <div className="w-full min-w-0">{children}</div>;
  }

  return (
    <div className="app flex h-[100dvh] w-full overflow-hidden">
      <div className="app-aurora" aria-hidden="true">
        <i />
        <i />
        <i />
      </div>
      <div className="hidden h-full shrink-0 md:flex">
        <Suspense fallback={<aside className="app-sidebar h-full w-[68px]" />}>
          <Sidebar />
        </Suspense>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex shrink-0 items-center gap-2 px-3 py-2 md:hidden">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation menu"
            className="rounded-md p-2 text-[var(--text)] hover:bg-[var(--hover)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
          >
            <Menu size={20} />
          </button>
          <Logo size={26} />
        </div>
        <MainColumn>{children}</MainColumn>
      </div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={close} aria-hidden="true" />
          <div className="app-drawer absolute inset-y-0 left-0 flex max-w-[calc(100vw-8px)]">
            <Suspense fallback={null}>
              <Sidebar />
            </Suspense>
            <button
              ref={closeRef}
              type="button"
              onClick={close}
              aria-label="Close navigation menu"
              className="m-2 h-9 w-9 shrink-0 rounded-md bg-[var(--panel)] p-2 text-[var(--text)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
            >
              <X size={18} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
