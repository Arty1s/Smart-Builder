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
      className={`flex-1 overflow-auto p-6 ${
        reading ? "mx-auto w-full max-w-[780px]" : "w-full"
      }`}
    >
      {children}
    </main>
  );
}