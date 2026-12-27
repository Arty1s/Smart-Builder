import type { Metadata } from "next";
import Link from "next/link";
import NewsletterSignup from "@/components/site/NewsletterSignup";
import SitePage, { SiteHero } from "@/components/site/SitePage";
import { articleDate, getArticles } from "@/lib/blog";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Blog",
  description: "News from the Skept team, and what changed in each update.",
  alternates: { types: { "application/rss+xml": "/blog/feed.xml" } },
};

export default async function BlogPage() {
  const articles = await getArticles();
  return (
    <SitePage>
      <SiteHero title="From the Skept team.">What we&apos;re building, why, and what changed in each update.</SiteHero>
      {articles.length ? (
        <ul className="sx-docs sx-posts">
          {articles.map((a) => (
            <li key={a.slug}>
              <Link href={`/blog/${a.slug}`}>
                <small>
                  <time dateTime={a.published_at}>{articleDate(a.published_at)}</time>
                  {a.kind === "update" ? <span>Patch notes</span> : null}
                </small>
                <h2>{a.title}</h2>
                {a.summary ? <p>{a.summary}</p> : null}
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="sx-note">The first post isn&apos;t out yet. Sign up below and we&apos;ll tell you when it is.</p>
      )}
      <NewsletterSignup />
    </SitePage>
  );
}
