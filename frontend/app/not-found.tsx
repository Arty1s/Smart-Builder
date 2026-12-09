import Link from "next/link";
import Mascot from "@/components/chat/Mascot";

export default function NotFound() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)] flex flex-col items-center justify-center gap-4 px-4 text-center">
      <Mascot size={120} />
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="max-w-md text-sm text-[var(--muted)]">
        The page you are looking for does not exist or may have moved. Head back to chat and continue
        where you left off.
      </p>
      <Link
        href="/chat"
        className="rounded-md bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
      >
        Back to chat
      </Link>
    </div>
  );
}
