import type { ChatMessage } from "@/components/chat/MessageList";

export type BuildLanguage = "html" | "svg" | "jsx";

/** Something in a chat that can be shown running: a page, a graphic or a React component. */
export type Build = {
  id: string;
  title: string;
  language: BuildLanguage;
  code: string;
  /** The code block it came from, before CSS and JavaScript from the same answer were added. */
  source: string;
};

const FENCE = /(?:^|\n)[ \t]*```([^\s`]*)[^\n]*\n([\s\S]*?)\n?[ \t]*```(?=\s|$)/g;

/** What a code block can be previewed as, or null. */
export function previewLanguage(lang: string, code: string): BuildLanguage | null {
  const l = lang.toLowerCase();
  const start = code.trimStart().slice(0, 200).toLowerCase();
  if (l === "svg" || ((l === "xml" || l === "") && start.startsWith("<svg"))) return "svg";
  if (l === "html" || l === "htm") return start.startsWith("<svg") ? "svg" : "html";
  if (l === "" && (start.startsWith("<!doctype html") || start.startsWith("<html"))) return "html";
  if (l === "jsx" || l === "tsx" || l === "react") return "jsx";
  if (/^(js|javascript|ts|typescript)$/.test(l) && /from\s+["']react["']/.test(code)) return "jsx";
  return null;
}

function titleOf(language: BuildLanguage, code: string): string {
  const found =
    language === "jsx"
      ? code.match(/export\s+default\s+(?:function|class)\s+(\w+)/)?.[1] ?? code.match(/export\s+default\s+(\w+)\s*;?/)?.[1]
      : code.match(/<title[^>]*>([^<]+)<\/title>/i)?.[1] ?? code.match(/<h1[^>]*>([^<]+)<\/h1>/i)?.[1];
  const text = (found || "").replace(/\s+/g, " ").trim();
  return text.slice(0, 80) || { html: "Page", svg: "Graphic", jsx: "Component" }[language];
}

function addBefore(html: string, closing: RegExp, extra: string, atEnd: boolean): string {
  const at = html.search(closing);
  if (at >= 0) return `${html.slice(0, at)}${extra}\n${html.slice(at)}`;
  return atEnd ? `${html}\n${extra}` : `${extra}\n${html}`;
}

/** Every previewable thing in a chat, oldest first. */
export function extractBuilds(messages: ChatMessage[]): Build[] {
  const out: Build[] = [];
  for (const m of messages) {
    if (m.role === "system") continue;
    const text = m.content || "";
    const blocks = Array.from(text.matchAll(FENCE), (x) => ({ lang: x[1], code: x[2] }));
    if (blocks.length === 0 && /^\s*(<!doctype html|<html)/i.test(text)) blocks.push({ lang: "html", code: text });
    const css = blocks.filter((b) => b.lang.toLowerCase() === "css").map((b) => b.code);
    const js = blocks.filter((b) => /^(js|javascript)$/i.test(b.lang) && !previewLanguage(b.lang, b.code)).map((b) => b.code);
    blocks.forEach((b, i) => {
      const language = previewLanguage(b.lang, b.code);
      if (!language || !b.code.trim()) return;
      let code = b.code;
      if (language === "html") {
        // Answers often give the page, its styles and its script as three blocks.
        if (css.length) code = addBefore(code, /<\/head>/i, `<style>\n${css.join("\n")}\n</style>`, false);
        if (js.length) code = addBefore(code, /<\/body>/i, `<script>\n${js.join("\n")}\n</script>`, true);
      } else if (language === "jsx" && css.length) {
        code = `${code}\n\n/* styles */\nconst __css = ${JSON.stringify(css.join("\n"))};\nif (typeof document !== "undefined") { const s = document.createElement("style"); s.textContent = __css; document.head.appendChild(s); }`;
      }
      out.push({ id: `${m.id}-${i}`, title: titleOf(language, b.code), language, code, source: b.code });
    });
  }
  return out;
}

/** Big enough to be the point of the answer, so the canvas opens by itself. */
export function isWholeBuild(b: Build): boolean {
  return b.language !== "html" || b.code.length > 400 || /<html|<body/i.test(b.code);
}

const CDNS = "https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com https://cdn.tailwindcss.com https://esm.sh";

/**
 * Rules for previewed code, on top of the frame's sandbox. Libraries, images and fonts load,
 * but the page can't send what someone types into it anywhere by request or form.
 */
const POLICY = [
  "default-src 'none'",
  `script-src 'unsafe-inline' 'unsafe-eval' blob: data: ${CDNS}`,
  "style-src 'unsafe-inline' https:",
  "img-src https: data: blob:",
  "font-src https: data:",
  "media-src https: data: blob:",
  "worker-src blob:",
  "form-action 'none'",
  "base-uri 'none'",
].join("; ");

/** Links would load this app inside the frame, so in-page links scroll and the rest do nothing. */
const LINKS = `<script>document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest("a[href]");if(!a)return;e.preventDefault();var h=a.getAttribute("href");if(h.charAt(0)==="#"){var t=h.length>1&&document.getElementById(decodeURIComponent(h.slice(1)));t?t.scrollIntoView({behavior:"smooth"}):h==="#"&&scrollTo({top:0,behavior:"smooth"})}});</script>`;

const HEAD = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="${POLICY}">${LINKS}`;

const REACT = `<script crossorigin src="https://cdn.jsdelivr.net/npm/react@18.3.1/umd/react.production.min.js" integrity="sha384-DGyLxAyjq0f9SPpVevD6IgztCFlnMF6oW/XQGmfe+IsZ8TqEiDrcHkMLKI6fiB/Z"></script>
<script crossorigin src="https://cdn.jsdelivr.net/npm/react-dom@18.3.1/umd/react-dom.production.min.js" integrity="sha384-gTGxhz21lVGYNMcdJOyq01Edg0jhn/c22nsx0kyqP0TxaV5WVdsSH1fSDUf5YJj1"></script>
<script crossorigin src="https://cdn.jsdelivr.net/npm/@babel/standalone@7.29.21/babel.min.js" integrity="sha384-vkL1ecv84ta94YFcpP/5DTvtKSQDpzbXR3fvB4YSX4A7ogfR5lyBoG9AGbfr6NlR"></script>`;

const RUN_JSX = `<script>
(function () {
  var root = document.getElementById("root");
  function fail(e) {
    var p = document.createElement("pre");
    p.style.cssText = "margin:16px;padding:12px;white-space:pre-wrap;font:13px/1.5 monospace;color:#8a1c1c;background:#fff1f1;border-radius:8px";
    p.textContent = (e && e.message) || String(e);
    document.body.replaceChildren(p);
  }
  addEventListener("error", function (e) { fail(e.error || e.message); });
  if (!window.React || !window.ReactDOM || !window.Babel) return fail("React couldn't be loaded, so this can't be shown. Check your connection.");
  function load(name) {
    if (name === "react") return React;
    if (name === "react-dom" || name === "react-dom/client") return ReactDOM;
    if (/\\.css$/.test(name)) return {};
    throw new Error("The preview can't load \\"" + name + "\\". It has React only, without other packages or files.");
  }
  try {
    var code = Babel.transform(SOURCE + "\\n;try{if(!exports.default)exports.default=App}catch(e){}", {
      filename: "App.tsx",
      presets: [["react", { runtime: "classic" }], ["typescript", { isTSX: true, allExtensions: true }], ["env", { modules: "commonjs", targets: { chrome: "90" } }]]
    }).code;
    var mod = { exports: {} };
    new Function("require", "exports", "module", "React", "ReactDOM", code)(load, mod.exports, mod, React, ReactDOM);
    var made = mod.exports.default || Object.values(mod.exports).find(function (x) { return typeof x === "function"; });
    if (made) ReactDOM.createRoot(root).render(React.createElement(made));
  } catch (e) { fail(e); }
})();
</script>`;

/** A full document for the preview frame. */
export function previewDocument(language: BuildLanguage, code: string): string {
  if (language === "svg") {
    return `${HEAD}<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#fff}svg{max-width:100%;max-height:100vh}</style>${code}`;
  }
  if (language === "jsx") {
    // "<" is escaped so the code can't close the script it is carried in.
    const source = JSON.stringify(code).replace(/</g, "\\u003c").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
    const tailwind = /className=/.test(code) ? `<script src="https://cdn.tailwindcss.com/3.4.16"></script>` : "";
    return `${HEAD}${tailwind}<style>body{margin:0}</style><div id="root"></div>${REACT}${RUN_JSX.replace("SOURCE", () => source)}`;
  }
  return `${HEAD}${code}`;
}

const EXTENSION: Record<BuildLanguage, [string, string]> = {
  html: ["html", "text/html"],
  svg: ["svg", "image/svg+xml"],
  jsx: ["jsx", "text/plain"],
};

export function downloadBuild(title: string, language: BuildLanguage, code: string) {
  const [ext, type] = EXTENSION[language];
  const url = URL.createObjectURL(new Blob([code], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "preview"}.${ext}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
