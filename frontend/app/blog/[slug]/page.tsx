import { cache } from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import ArticleBody from "@/components/site/ArticleBody";
import NewsletterSignup from "@/components/site/NewsletterSignup";
import SitePage from "@/components/site/SitePage";
import { articleDate, coverUrl, getArticle, PUBLIC_MEDIA } from "@/lib/blog";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

type Props = { params: { slug: string } };

// One request, shared by the metadata and the page.
const load = cache(getArticle);

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const a = await load(params.slug);
  if (!a) return { title: "Not found" };
  const site = siteUrl();
  return {
    title: a.title,
    description: a.summary || undefined,
    alternates: { canonical: `${site}/blog/${a.slug}` },
    openGraph: {
      type: "article",
      title: a.title,
      description: a.summary || undefined,
      url: `${site}/blog/${a.slug}`,
      publishedTime: a.published_at,
      ...(a.cover ? { images: [coverUrl(site, a.cover)] } : {}),
    },
  };
}

export default async function ArticlePage({ params }: Props) {
  const a = await load(params.slug);
  if (!a) notFound();
  return (
    <SitePage>
      <article className="sx-article">
        <Link href="/blog" className="sx-link">
          All posts
        </Link>
        <h1 className="lx-h2">{a.title}</h1>
        {a.summary ? <p className="lx-sub">{a.summary}</p> : null}
        <p className="sx-article-meta">
          <time dateTime={a.published_at}>{articleDate(a.published_at)}</time>
          {a.kind === "update" ? <span>Patch notes</span> : null}
        </p>
        {a.cover ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img className="sx-article-cover" src={`${PUBLIC_MEDIA}${a.cover}`} alt="" />
        ) : null}
        <div className="sx-prose">
          <ArticleBody body={a.body} mediaBase={PUBLIC_MEDIA} />
        </div>
      </article>
      <NewsletterSignup />
    </SitePage>
  );
}
