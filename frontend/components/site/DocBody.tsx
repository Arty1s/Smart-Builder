import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export type DocSection = { id: string; title: string; body: string };

/** Contents list plus Markdown sections: the guide and the legal documents. */
export default function DocBody({ sections }: { sections: DocSection[] }) {
  return (
    <div className="sx-doc">
      <nav className="sx-toc" aria-label="On this page">
        <ul>
          {sections.map((s) => (
            <li key={s.id}>
              <a href={`#${s.id}`}>{s.title}</a>
            </li>
          ))}
        </ul>
      </nav>
      <div className="sx-prose">
        {sections.map((s) => (
          <section key={s.id} id={s.id}>
            <h2>{s.title}</h2>
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                table: ({ children }) => (
                  <div className="sx-scroll">
                    <table>{children}</table>
                  </div>
                ),
              }}
            >
              {s.body}
            </ReactMarkdown>
          </section>
        ))}
      </div>
    </div>
  );
}
