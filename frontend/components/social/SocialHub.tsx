"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, CalendarDays, Eye, LayoutList, Mail, Newspaper, PenLine, Rocket, Users, type LucideIcon } from "lucide-react";
import Logo from "@/components/brand/Logo";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Spinner from "@/components/ui/Spinner";
import Accounts from "@/components/social/Accounts";
import BlogView from "@/components/social/BlogView";
import CalendarView from "@/components/social/CalendarView";
import Composer, { type ComposerStart } from "@/components/social/Composer";
import LiveBrowser from "@/components/social/LiveBrowser";
import NewsletterView from "@/components/social/NewsletterView";
import PostList from "@/components/social/PostList";
import ReminderButton from "@/components/social/ReminderButton";
import Upcoming from "@/components/social/Upcoming";
import UpdatesView from "@/components/social/UpdatesView";
import { useDue } from "@/components/social/useDue";
import { useAuth } from "@/lib/auth";
import { addDays, canChange, daysFromToday, errorText, inDays, isDue, social, when, type LiveState, type SocialHubData, type SocialPost } from "@/lib/social";

type View = "write" | "posts" | "calendar" | "blog" | "newsletter" | "updates" | "accounts";

const VIEWS: Array<{ id: View; label: string; icon: LucideIcon }> = [
  { id: "write", label: "Write", icon: PenLine },
  { id: "posts", label: "Posts", icon: LayoutList },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
  { id: "blog", label: "Blog", icon: Newspaper },
  { id: "newsletter", label: "Newsletter", icon: Mail },
  { id: "updates", label: "Patch notes", icon: Rocket },
  { id: "accounts", label: "Accounts", icon: Users },
];
const POLL_MS = 5000;

export default function SocialHub() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [view, setView] = useState<View>("write");
  const [hub, setHub] = useState<SocialHubData | null>(null);
  const [posts, setPosts] = useState<SocialPost[]>([]);
  const [editing, setEditing] = useState<SocialPost | null>(null);
  const [start, setStart] = useState<ComposerStart | undefined>();
  const [draftKey, setDraftKey] = useState(0);
  const [focus, setFocus] = useState<number | null>(null);
  const [live, setLive] = useState<LiveState | null>(null);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const loaded = useRef(false);
  const [openArticle, setOpenArticle] = useState<number | null>(null);
  const due = useDue();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = useCallback(async () => {
    try {
      const [h, p] = await Promise.all([social.hub(), social.posts()]);
      setHub(h);
      setPosts(p);
      if (!loaded.current) {
        loaded.current = true;
        if (!h.accounts.length) setView("accounts");
        else if (p.some(isDue)) setView("posts");
      }
    } catch (e: any) {
      if (e?.status === 403) setForbidden(true);
      else if (!loaded.current) setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    if (!user || forbidden) return;
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [user, forbidden, load]);

  const act = useCallback(
    async (fn: () => Promise<unknown>) => {
      setError(null);
      setNotice(null);
      try {
        await fn();
      } catch (e) {
        setError(errorText(e));
      }
      await load();
    },
    [load]
  );

  const go = (v: View) => {
    setView(v);
    setFocus(null);
    setOpenArticle(null);
    setNotice(null);
    setError(null);
  };

  const compose = (post: SocialPost | null, from?: ComposerStart) => {
    setEditing(post);
    setStart(from);
    setDraftKey((k) => k + 1);
    go("write");
  };

  const openPost = (p: SocialPost) => {
    if (canChange(p) && !isDue(p)) return compose(p);
    go("posts");
    setFocus(p.id);
  };

  const openLive = async (args: Parameters<typeof social.openSession>[0]) => {
    setOpening(true);
    await act(async () => setLive((await social.openSession(args)).session));
    setOpening(false);
  };

  if (forbidden || (user && !user.is_admin)) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <EmptyState title="The social hub is for the Skept team" action={<Button onClick={() => router.push("/chat")}>Back to Skept</Button>} />
      </div>
    );
  }
  if (!hub) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        {error ? <ErrorBanner message={error} /> : <Spinner />}
      </div>
    );
  }

  const badges: Partial<Record<View, number>> = { posts: posts.filter(isDue).length, newsletter: due.newsletters.length };
  const running = hub.browser.session;
  const title = view === "write" ? (editing ? "Edit post" : "Write a post") : VIEWS.find((v) => v.id === view)!.label;

  return (
    <div className="flex h-dvh w-full flex-col overflow-hidden bg-[var(--bg)] md:flex-row">
      <aside className="flex shrink-0 flex-col border-b border-[var(--border)] bg-[var(--sidebar)] md:w-[220px] md:border-b-0 md:border-r">
        <div className="flex items-center gap-2.5 px-4 pb-2 pt-4 md:pb-5">
          <Logo size={30} showWordmark={false} />
          <span className="text-[16px] font-semibold tracking-[-0.02em]">Social hub</span>
        </div>
        <nav aria-label="Social hub" className="flex gap-1 overflow-x-auto px-3 pb-2 md:flex-col md:pb-0">
          {VIEWS.map((v) => (
            <button
              key={v.id}
              type="button"
              aria-current={view === v.id ? "page" : undefined}
              onClick={() => (v.id === "write" ? compose(null) : go(v.id))}
              className={`flex shrink-0 items-center gap-3 rounded-[10px] px-3 py-2 text-[14px] font-medium ${
                view === v.id ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
              }`}
            >
              <v.icon size={17} className={view === v.id ? "text-[var(--accent-text)]" : ""} />
              <span className="md:flex-1 md:text-left">{v.label}</span>
              {badges[v.id] ? (
                <span className="rounded-full bg-[var(--warning-bg)] px-2 text-[11.5px] font-semibold tabular-nums text-[var(--warning)]" aria-label={`${badges[v.id]} due now`}>
                  {badges[v.id]}
                </span>
              ) : null}
            </button>
          ))}
        </nav>
        <div className="mt-auto hidden p-3 md:block">
          <Link href="/admin/analytics" className="flex items-center gap-2 rounded-[10px] px-3 py-2 text-[13px] text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]">
            <ArrowLeft size={15} /> Back to Skept
          </Link>
        </div>
      </aside>

      <main id="main" className="min-h-0 min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[1120px] px-5 py-6 sm:px-8 sm:py-8">
          <header className="mb-6 flex flex-wrap items-center gap-3">
            <h1 className="flex-1 text-[26px] font-semibold">{title}</h1>
            {running && !live ? (
              <Button variant="secondary" size="sm" onClick={() => setLive(running)}>
                <Eye size={14} /> {running.account_name} is open
              </Button>
            ) : null}
            <ReminderButton />
          </header>

          <div className="mb-5 space-y-3 empty:hidden">
            {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}
            {notice ? (
              <p role="status" className="rounded-lg border border-[var(--success-line)] bg-[var(--success-bg)] px-4 py-2.5 text-[13.5px] text-[var(--success)]">
                {notice}
              </p>
            ) : null}
          </div>

          {view === "write" ? (
            <>
              <Composer
                key={draftKey}
                hub={hub}
                post={editing}
                start={start}
                onOpenAccounts={() => go("accounts")}
                onSaved={(saved, action) => {
                  void load();
                  if (action === "schedule" && !editing) {
                    // Stay here, so several posts can be queued one after another.
                    const at = new Date(saved.scheduled_at!);
                    compose(null, { at: addDays(at, 1), targets: saved.deliveries.map((d) => d.account_id) });
                    setNotice(`Scheduled for ${when(saved.scheduled_at)} (${inDays(daysFromToday(at)).toLowerCase()}). You can write the next one.`);
                    return;
                  }
                  setEditing(null);
                  go("posts");
                  setFocus(saved.id);
                  setNotice(
                    action === "draft" ? "Draft saved." : action === "schedule" ? `Scheduled for ${when(saved.scheduled_at)}.` : "Ready to post below."
                  );
                }}
              />
              <Upcoming hub={hub} posts={posts.filter((p) => p.id !== editing?.id)} onOpen={openPost} />
            </>
          ) : null}
          {view === "posts" ? (
            <>
              {focus ? (
                <button type="button" onClick={() => go("posts")} className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-[var(--accent-text)] hover:underline">
                  <ArrowLeft size={14} /> All posts
                </button>
              ) : null}
              <PostList
                hub={hub}
                posts={posts}
                focus={focus}
                act={act}
                onEdit={compose}
                onCompose={() => compose(null)}
                onFinish={(d) => openLive({ purpose: "finish", delivery_id: d.id })}
              />
            </>
          ) : null}
          {view === "calendar" ? (
            <CalendarView
              hub={hub}
              posts={posts}
              onOpen={openPost}
              onAdd={(at) => compose(null, { at })}
              onMove={(p, at) => act(() => social.movePost(p.id, at))}
            />
          ) : null}
          {view === "blog" ? <BlogView key={openArticle ?? "list"} openId={openArticle} onNotice={setNotice} /> : null}
          {view === "newsletter" ? <NewsletterView onNotice={setNotice} /> : null}
          {view === "updates" ? (
            <UpdatesView
              onDrafted={(made) => {
                go("blog");
                setOpenArticle(made.article ?? null);
                const also = [made.newsletter ? "Newsletter" : "", made.social ? "Posts" : ""].filter(Boolean).join(" and ");
                setNotice(`Here is the blog draft.${also ? ` The other drafts are under ${also}.` : ""} Nothing is published yet.`);
                void load();
              }}
            />
          ) : null}
          {view === "accounts" ? (
            <Accounts hub={hub} act={act} onChanged={load} onLive={(purpose, a) => openLive({ purpose, account_id: a.id })} />
          ) : null}
        </div>
      </main>

      {opening && !live ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center gap-3 bg-black/60 text-sm text-white" role="status">
          <Spinner /> Starting the browser
        </div>
      ) : null}
      {live ? (
        <LiveBrowser
          initial={live}
          onClose={() => {
            setLive(null);
            void load();
          }}
        />
      ) : null}
    </div>
  );
}
