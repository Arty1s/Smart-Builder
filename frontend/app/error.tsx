"use client";

import Link from "next/link";
import { useEffect } from "react";
import Mascot from "@/components/chat/Mascot";

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // eslint-disable-next-line no-console
    console.error(error);
  }, [error]);

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)] flex flex-col items-center justify-center gap-4 px-4 text-center">
      <Mascot size={96} />
      <h1 className="text-2xl font-semibold">Something went wrong</h1>
      <p className="max-w-md text-sm text-[var(--muted)]">
        An unexpected error occurred. You can try again or return to chat.
      </p>
      <div className="flex gap-3">
        <button
          type="button"
          onClick={() => reset()}
          className="rounded-md bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
        >
          Try again
        </button>
        <Link
          href="/chat"
          className="rounded-md border border-[var(--border)] px-5 py-2.5 text-sm font-medium text-[var(--text)] hover:bg-[var(--panel)]"
        >
          Back to chat
        </Link>
      </div>
    </div>
  );
}
