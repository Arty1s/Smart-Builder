"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Spinner from "@/components/ui/Spinner";

/** Renders children only for admins. The API enforces the same rule. */
export default function AdminGate({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);
  if (loading || !user) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user.is_admin) {
    return <p className="py-20 text-center text-[14px] text-[var(--text-secondary)]">This page is only for the team that runs the platform.</p>;
  }
  return <>{children}</>;
}
