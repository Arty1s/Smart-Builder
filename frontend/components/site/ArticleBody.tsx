import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

/** Article Markdown. Uploaded images are written as `media:<file id>` and load from `mediaBase`. */
export default function ArticleBody({ body, mediaBase }: { body: string; mediaBase: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      urlTransform={(url) => (url.startsWith("media:") ? mediaBase + encodeURIComponent(url.slice(6)) : defaultUrlTransform(url))}
      components={{
        table: ({ children }) => (
          <div className="sx-scroll">
            <table>{children}</table>
          </div>
        ),
      }}
    >
      {body}
    </ReactMarkdown>
  );
}
