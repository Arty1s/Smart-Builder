"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ExternalLink, ImagePlus, Plus, Share2, Trash2, X } from "lucide-react";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import EmptyState from "@/components/ui/EmptyState";
import ErrorBanner from "@/components/ui/ErrorBanner";
import Input from "@/components/ui/Input";
import Select from "@/components/ui/Select";
import Spinner from "@/components/ui/Spinner";
import MarkdownEditor from "@/components/social/MarkdownEditor";
import { content, isLive, type Article, type ArticleInput } from "@/lib/content";
import { errorText, social, toLocalInput, when } from "@/lib/social";

/** `openId`: an article to open right away, e.g. a patch note that was just drafted. */
export default function BlogView({ openId, onNotice }: { openId: number | null; onNotice: (text: string) => void }) {
  const [articles, setArticles] = useState<Article[] | null>(null);
  const [editing, setEditing] = useState<Article | "new" | null>(null);
  const [deleting, setDeleting] = useState<Article | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await content.articles();
      setArticles(list);
      return list;
    } catch (e) {
      setError(errorText(e));
      return [];
    }
  }, []);

  useEffect(() => {
    void load().then((list) => {
      if (openId) setEditing(list.find((a) => a.id === openId) ?? null);
    });
  }, [load, openId]);

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorText(e));
    }
    await load();
  };

  if (editing) {
    return (
      <ArticleEditor
        article={editing === "new" ? null : editing}
        onBack={() => setEditing(null)}
        onSaved={(a) => {
          setEditing(null);
          onNotice(a.status === "draft" ? "Draft saved." : isLive(a) ? "It's live on the website." : `It goes live ${when(a.published_at)}.`);
          void load();
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      {error ? <ErrorBanner message={error} /> : null}
      <div className="flex justify-end">
        <Button onClick={() => setEditing("new")}>
          <Plus size={15} /> Write an article
        </Button>
      </div>
      {!articles && !error ? <Spinner /> : null}
      {articles && !articles.length ? (
        <div className="surface">
          <EmptyState title="No articles yet" description="Articles and patch notes show up on the website's blog once you publish them." />
        </div>
      ) : null}
      {articles?.length ? (
        <ul className="surface divide-y divide-[var(--border)]">
          {articles.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 p-4 sm:px-5">
              <button type="button" onClick={() => setEditing(a)} className="min-w-[200px] flex-1 text-left hover:text-[var(--accent-text)]">
                <span className="font-semibold">{a.title}</span>
                <span className="mt-0.5 block text-[13px] text-[var(--muted)]">
                  {a.kind === "update" ? "Patch notes, " : ""}
                  {a.status === "draft" ? `draft from ${when(a.created_at)}` : `${isLive(a) ? "live since" : "goes live"} ${when(a.published_at)}`}
                </span>
              </button>
              <Badge variant={a.status === "draft" ? "muted" : isLive(a) ? "success" : "accent"}>
                {a.status === "draft" ? "Draft" : isLive(a) ? "Live" : "Scheduled"}
              </Badge>
              <div className="flex gap-1">
                {isLive(a) ? (
                  <a href={`/blog/${a.slug}`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 px-2 text-[13px] text-[var(--accent-text)] hover:underline">
                    View <ExternalLink size={12} />
                  </a>
                ) : null}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    run(async () => {
                      await content.shareArticle(a.id, ["newsletter", "social"]);
                      onNotice("Made a newsletter draft and a social post draft from it. You'll find them under Newsletter and Posts.");
                    })
                  }
                >
                  <Share2 size={14} /> Reuse
                </Button>
                <Button size="sm" variant="ghost" aria-label={`Delete ${a.title}`} onClick={() => setDeleting(a)}>
                  <Trash2 size={14} />
                </Button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title={`Delete “${deleting?.title}”?`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const a = deleting!;
                setDeleting(null);
                void run(() => content.deleteArticle(a.id));
              }}
            >
              Delete
            </Button>
          </>
        }
      >
        {deleting && isLive(deleting) ? "It disappears from the website, and links to it stop working." : "The draft can't be brought back."}
      </Dialog>
    </div>
  );
}

function ArticleEditor({ article, onBack, onSaved }: { article: Article | null; onBack: () => void; onSaved: (a: Article) => void }) {
  const [form, setForm] = useState(() => ({
    kind: article?.kind ?? ("post" as Article["kind"]),
    title: article?.title ?? "",
    slug: article?.slug ?? "",
    summary: article?.summary ?? "",
    body: article?.body ?? "",
    cover: article?.cover ?? null,
  }));
  const planned = article?.status === "published" && !isLive(article) ? toLocalInput(new Date(article.published_at!)) : "";
  const [at, setAt] = useState(planned);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const live = !!article && isLive(article);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));

  const save = async (action: ArticleInput["action"]) => {
    setBusy(true);
    setError(null);
    try {
      // Emptying the date of a planned article means it goes live now.
      const time = at ? new Date(at) : planned ? new Date() : null;
      onSaved(await content.saveArticle(article?.id ?? null, { ...form, action, publish_at: action === "publish" ? (time?.toISOString() ?? null) : null }));
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  const label = "block text-[13px] text-[var(--text-secondary)]";
  return (
    <div className="space-y-4">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-[13px] text-[var(--accent-text)] hover:underline">
        <ArrowLeft size={14} /> All articles
      </button>
      {error ? <ErrorBanner message={error} /> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="space-y-4">
          <label className={label}>
            Title
            <Input className="mt-1.5" maxLength={200} value={form.title} onChange={(e) => set({ title: e.target.value })} />
          </label>
          <label className={label}>
            Summary, shown in the list and in link previews
            <Input className="mt-1.5" maxLength={400} value={form.summary} onChange={(e) => set({ summary: e.target.value })} />
          </label>
          <MarkdownEditor label="Article text" value={form.body} onChange={(body) => set({ body })} onError={setError} />
        </div>
        <aside className="surface h-fit space-y-4 p-5">
          {!live ? (
            <label className={label}>
              Goes live
              <Input className="mt-1.5" type="datetime-local" value={at} min={toLocalInput(new Date())} onChange={(e) => setAt(e.target.value)} />
              <span className="mt-1 block text-[12px] text-[var(--muted)]">Leave empty to publish right away.</span>
            </label>
          ) : null}
          <Button className="w-full" disabled={busy || !form.title.trim() || !form.body.trim()} onClick={() => save("publish")}>
            {live ? "Save changes" : at ? "Schedule" : "Publish now"}
          </Button>
          <Button variant="secondary" className="w-full" disabled={busy || !form.title.trim()} onClick={() => save("draft")}>
            {article?.status === "published" ? "Back to draft" : "Save as draft"}
          </Button>
          <div className="space-y-4 border-t border-[var(--border)] pt-4">
            <label className={label}>
              Type
              <Select
                className="mt-1.5 w-full"
                value={form.kind}
                onChange={(e) => set({ kind: e.target.value as Article["kind"] })}
                options={[
                  { value: "post", label: "Article" },
                  { value: "update", label: "Patch notes" },
                ]}
              />
            </label>
            <label className={label}>
              Address
              <Input className="mt-1.5" maxLength={120} placeholder="Made from the title" value={form.slug} onChange={(e) => set({ slug: e.target.value })} />
              <span className="mt-1 block text-[12px] text-[var(--muted)]">
                {live ? "Changing this breaks links people already have." : "The part after /blog/"}
              </span>
            </label>
            <Cover value={form.cover} onChange={(cover) => set({ cover })} onError={setError} />
          </div>
        </aside>
      </div>
    </div>
  );
}

function Cover({ value, onChange, onError }: { value: string | null; onChange: (id: string | null) => void; onError: (m: string) => void }) {
  const [busy, setBusy] = useState(false);
  if (value) {
    return (
      <div className="relative">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={social.mediaUrl(value)} alt="Cover" className="w-full rounded-lg" />
        <button type="button" aria-label="Remove cover" onClick={() => onChange(null)} className="absolute right-1.5 top-1.5 rounded-full bg-black/70 p-1.5 text-white hover:bg-black">
          <X size={13} />
        </button>
      </div>
    );
  }
  return (
    <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-[var(--border-strong)] py-5 text-[13px] text-[var(--text-secondary)] focus-within:border-[var(--accent)] hover:border-[var(--accent)]">
      <ImagePlus size={15} /> {busy ? "Uploading" : "Add a cover image"}
      <input
        type="file"
        className="sr-only"
        accept="image/jpeg,image/png,image/gif,image/webp"
        onChange={async (e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          setBusy(true);
          try {
            onChange((await social.upload(f)).id);
          } catch (err) {
            onError(errorText(err));
          } finally {
            setBusy(false);
          }
        }}
      />
    </label>
  );
}
