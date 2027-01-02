import { INTRO_SEEN_KEY } from "./fx";

/**
 * Opening titles. There is no loading screen: the hero headline is the intro.
 * AI names roll through in headline type and land on "Every AI.", "One engine."
 * follows, and the headline settles into the page while the rest fades in.
 *
 * It is all CSS (see "Opening titles" in landing.css), so it starts at first
 * paint instead of waiting for React. This script only picks the version:
 *   lx-intro-play   first page load of a browser session
 *   lx-intro-quick  later loads: a short fade-up
 *   (neither)       no JS, reduced motion, a #section link, or in-app navigation
 * lx-intro-hold pauses it until the headline font is in, for 0.8 s at most.
 */
const BOOT = `(function(){try{
var c=document.documentElement.classList;
if(location.hash||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
var k=${JSON.stringify(INTRO_SEEN_KEY)},seen=false;
try{seen=sessionStorage.getItem(k)==="1";sessionStorage.setItem(k,"1")}catch(e){}
c.add(seen?"lx-intro-quick":"lx-intro-play","lx-intro-hold");
var go=function(){c.remove("lx-intro-hold")};
setTimeout(go,800);
document.fonts.load('600 1em "Geist Variable"').then(go,go);
}catch(e){document.documentElement.classList.remove("lx-intro-hold")}})()`;

export function IntroBoot() {
  return <script dangerouslySetInnerHTML={{ __html: BOOT }} />;
}

/** Read top to bottom; the last ones pass slowly enough to read. */
const NAMES = ["Llama", "Grok", "Mistral", "Kimi", "DeepSeek", "Qwen", "Perplexity", "Copilot", "Gemini", "Claude", "ChatGPT"];

/** Sits right before the h1 inside .lx-title and travels with its first line. */
export function IntroReel() {
  return (
    <>
      <div className="lx-reel" aria-hidden="true">
        {NAMES.map((n) => (
          <span key={n}>{n}</span>
        ))}
      </div>
      <div className="lx-reel-shade" aria-hidden="true" />
    </>
  );
}
