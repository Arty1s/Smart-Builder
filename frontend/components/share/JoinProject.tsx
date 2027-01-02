"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import Logo from "@/components/brand/Logo";
import Button from "@/components/ui/Button";
import Spinner from "@/components/ui/Spinner";

type Invite = {
  project: string | null;
  invited_by: string | null;
  role: "viewer" | "editor";
  state: "open" | "used" | "expired";
  for_one_address: boolean;
};

export default function JoinProject({ token }: { token: string }) {
  const [invite, setInvite] = useState<Invite | null>(null);
  const [me, setMe] = useState<{ email: string } | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    Promise.allSettled([api.get<Invite>(`/invites/${token}`), api.get<{ email: string }>("/auth/me")]).then(([i, u]) => {
      if (!current) return;
      if (i.status === "fulfilled") setInvite(i.value);
      else setError(i.reason instanceof ApiError ? i.reason.message : "Couldn't open the invite. Try again.");
      if (u.status === "fulfilled") setMe(u.value);
      setReady(true);
    });
    return () => {
      current = false;
    };
  }, [token]);

  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      const { project_id } = await api.post<{ project_id: number }>(`/invites/${token}/accept`);
      // A full load: public pages don't look up who is signed in, and the project page needs to know.
      window.location.assign(`/projects/${project_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work. Try again.");
      setBusy(false);
    }
  };

  const next = `next=${encodeURIComponent(`/join/${token}`)}`;
  const dead = invite && invite.state !== "open";

  return (
    <main className="app flex min-h-screen w-full flex-col items-center justify-center bg-[var(--bg)] px-5 text-[var(--text)]">
      <div className="surface w-full max-w-md p-7 text-center">
        <div className="mb-6 flex justify-center"><Logo size={32} /></div>
        {!ready ? (
          <div className="flex justify-center py-8"><Spinner /></div>
        ) : !invite || dead ? (
          <>
            <h1 className="text-xl font-semibold">This invite can&apos;t be used</h1>
            <p role="alert" className="mt-2 text-[15px] text-[var(--text-secondary)]">
              {dead
                ? invite.state === "used"
                  ? "Someone already used this link. If that was you, the project is in your projects list."
                  : "This link has expired. Ask for a new one."
                : error}
            </p>
            <Button className="mt-6" variant="secondary" onClick={() => window.location.assign("/projects")}>Go to your projects</Button>
          </>
        ) : (
          <>
            <h1 className="break-words text-xl font-semibold">{invite.project}</h1>
            <p className="mt-2 text-[15px] text-[var(--text-secondary)]">
              {invite.invited_by || "Someone"} invited you to {invite.role === "editor" ? "work on" : "view"} this project.
              {invite.for_one_address ? " Use the account with the email address the invite was made for." : ""}
            </p>
            {me ? (
              <>
                <Button className="mt-6 w-full" disabled={busy} onClick={accept}>{busy ? "Joining…" : "Join project"}</Button>
                <p className="mt-3 text-[13px] text-[var(--muted)]">Signed in as {me.email}</p>
              </>
            ) : (
              <div className="mt-6 space-y-2">
                <Link href={`/login?mode=register&${next}`} className="block">
                  <Button className="w-full">Create an account to join</Button>
                </Link>
                <Link href={`/login?${next}`} className="block">
                  <Button variant="secondary" className="w-full">Sign in</Button>
                </Link>
              </div>
            )}
            {error ? <p role="alert" className="mt-4 text-[13px] text-[var(--danger)]">{error}</p> : null}
          </>
        )}
      </div>
    </main>
  );
}
