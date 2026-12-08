"use client";

import { usePathname } from "next/navigation";
import React from "react";

export default function MainColumn({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "";
  const reading =
    pathname === "/chat" ||
    pathname.startsWith("/chat/") ||
    pathname === "/executions" ||
    pathname.startsWith("/executions/");
  return (
    <main
      className={`flex-1 min-w-0 overflow-auto ${
        reading ? "mx-auto w-full max-w-[860px] px-6 py-6" : "w-full p-6"
      }`}
    >
      {children}
    </main>
  );
}
