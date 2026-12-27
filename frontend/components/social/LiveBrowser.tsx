"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, CheckCircle2, Home, Loader2, RotateCw, ShieldCheck } from "lucide-react";
import Button from "@/components/ui/Button";
import ErrorBanner from "@/components/ui/ErrorBanner";
import PlatformIcon from "@/components/social/PlatformIcon";
import { errorText, social, type LiveState } from "@/lib/social";

const KEYS = new Set([
  "Enter", "Backspace", "Tab", "Delete", "Escape", "Home", "End", "PageUp", "PageDown",
  "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown",
]);
const SHORTCUTS = new Set(["a", "c", "x", "z", "y"]);

/** What a key press should send to the remote page, or null to leave it to our own page. */
export function keyMessage(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">) {
  const mod = (e.ctrlKey || e.metaKey) && !e.altKey;
  if (mod) {
    // Ctrl+V is left alone so the browser fires a paste event with the text.
    return SHORTCUTS.has(e.key.toLowerCase()) ? { t: "key", k: `Control+${e.key.toLowerCase()}` } : null;
  }
  if (KEYS.has(e.key)) return { t: "key", k: e.shiftKey ? `Shift+${e.key}` : e.key };
  if (Array.from(e.key).length === 1) return { t: "text", s: e.key };
  return null;
}

const TITLE: Record<string, string> = {
  login: "Log in to",
  test: "Test run on",
  finish: "Finish the post on",
  publish: "Publishing to",
};

export default function LiveBrowser({ initial, onClose }: { initial: LiveState; onClose: () => void }) {
  const [state, setState] = useState<LiveState>(initial);
  const [hasFrame, setHasFrame] = useState(false);
  const [ended, setEnded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  const ws = useRef<WebSocket | null>(null);
  const size = useRef({ w: initial.width, h: initial.height });
  const lastMove = useRef(0);
  const touch = useRef<{ x: number; y: number; moved: boolean } | null>(null);

  const send = useCallback((msg: Record<string, unknown>) => {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify(msg));
  }, []);

  useEffect(() => {
    let stopped = false;
    let retries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const draw = async (data: Blob) => {
      try {
        const image = await createImageBitmap(data);
        const el = canvas.current;
        if (!el || stopped) return;
        if (el.width !== image.width || el.height !== image.height) {
          el.width = image.width;
          el.height = image.height;
        }
        el.getContext("2d")?.drawImage(image, 0, 0);
        image.close();
        setHasFrame(true);
      } catch {
        // a broken frame; the next one replaces it
      }
    };

    const connect = async () => {
      try {
        const socket = new WebSocket(await social.liveUrl());
        if (stopped) return socket.close();
        ws.current = socket;
        socket.onmessage = (ev) => {
          retries = 0;
          if (typeof ev.data === "string") {
            const next = JSON.parse(ev.data) as LiveState;
            size.current = { w: next.width, h: next.height };
            setState(next);
          } else {
            void draw(ev.data as Blob);
          }
        };
        socket.onclose = (ev) => {
          if (stopped) return;
          if (ev.code === 4404) setEnded(true);
          else retry();
        };
      } catch {
        if (!stopped) retry();
      }
    };
    const retry = () => {
      retries += 1;
      if (retries > 6) setError("The live view lost its connection. Close this and open it again.");
      else timer = setTimeout(connect, 800 * retries);
    };

    void connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      ws.current?.close();
    };
  }, []);

  const at = (clientX: number, clientY: number) => {
    const box = canvas.current!.getBoundingClientRect();
    return {
      x: Math.round(((clientX - box.left) / box.width) * size.current.w),
      y: Math.round(((clientY - box.top) / box.height) * size.current.h),
    };
  };

  // React attaches wheel and touch listeners as passive, which can't stop our
  // own page from scrolling, so these are attached by hand.
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      send({ t: "wheel", ...at(e.clientX, e.clientY), dx: e.deltaX, dy: e.deltaY });
    };
    const start = (e: TouchEvent) => {
      e.preventDefault();
      touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY, moved: false };
    };
    const move = (e: TouchEvent) => {
      e.preventDefault();
      const from = touch.current;
      if (!from) return;
      const { clientX, clientY } = e.touches[0];
      if (!from.moved && Math.hypot(clientX - from.x, clientY - from.y) < 8) return;
      send({ t: "wheel", ...at(clientX, clientY), dx: from.x - clientX, dy: (from.y - clientY) * 2 });
      touch.current = { x: clientX, y: clientY, moved: true };
    };
    const end = (e: TouchEvent) => {
      e.preventDefault();
      const from = touch.current;
      touch.current = null;
      if (!from || from.moved) return;
      const p = at(from.x, from.y);
      send({ t: "down", ...p });
      send({ t: "up", ...p });
    };
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("touchstart", start, { passive: false });
    el.addEventListener("touchmove", move, { passive: false });
    el.addEventListener("touchend", end, { passive: false });
    return () => {
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("touchstart", start);
      el.removeEventListener("touchmove", move);
      el.removeEventListener("touchend", end);
    };
  }, [send]);

  const watching = state.purpose === "publish";

  const finish = async (outcome?: "published") => {
    if (watching || ended) {
      if (outcome && state.delivery_id) await social.resolve(state.delivery_id, outcome).catch(() => undefined);
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await social.closeSession();
      if (outcome && state.delivery_id) await social.resolve(state.delivery_id, outcome);
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  let host = "";
  try {
    host = new URL(state.url).hostname;
  } catch {
    // no page yet
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`${TITLE[state.purpose]} ${state.account_name}`}
      className="fixed inset-0 z-50 flex flex-col bg-[var(--bg)]"
    >
      <div className="flex flex-wrap items-center gap-3 border-b border-[var(--border)] bg-[var(--sidebar)] px-4 py-3">
        <PlatformIcon platform={state.platform} size={30} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold">
            {TITLE[state.purpose]} {state.account_name}
          </div>
          <div className="text-[13px] text-[var(--text-secondary)]" aria-live="polite">
            {ended ? "The browser has closed. Anything you logged in to is saved." : state.note}
          </div>
        </div>
        {state.logged_in && !ended ? (
          <span className="inline-flex items-center gap-1.5 text-[13px] font-medium text-[var(--success)]">
            <CheckCircle2 size={15} /> Logged in
          </span>
        ) : null}
        <div className="flex gap-2">
          {state.purpose === "finish" ? (
            <>
              <Button variant="secondary" disabled={busy} onClick={() => finish()}>
                Close, not posted
              </Button>
              <Button disabled={busy} onClick={() => finish("published")}>
                I posted it
              </Button>
            </>
          ) : (
            <Button variant={state.purpose === "login" && state.logged_in ? "primary" : "secondary"} disabled={busy} onClick={() => finish()}>
              {watching ? "Stop watching" : ended ? "Close" : state.purpose === "login" && state.logged_in ? "Save and close" : "Close"}
            </Button>
          )}
        </div>
      </div>

      {error ? (
        <div className="px-4 pt-3">
          <ErrorBanner message={error} />
        </div>
      ) : null}

      <div className="flex min-h-0 flex-1 items-center justify-center p-3 sm:p-5">
        <div className="flex max-h-full w-full max-w-[1180px] flex-col overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--panel)] shadow-[var(--shadow-lg)]">
          <div className="flex items-center gap-1 border-b border-[var(--border)] px-2 py-1.5">
            {(
              [
                ["back", "Back", ArrowLeft],
                ["reload", "Reload", RotateCw],
                ["home", "Home page", Home],
              ] as const
            ).map(([t, label, Icon]) => (
              <button
                key={t}
                type="button"
                title={label}
                aria-label={label}
                disabled={!state.interactive || ended}
                onClick={() => send({ t })}
                className="rounded-md p-2 text-[var(--text-secondary)] hover:bg-[var(--hover)] disabled:opacity-40"
              >
                <Icon size={15} />
              </button>
            ))}
            <div className="ml-1 min-w-0 flex-1 truncate rounded-md bg-[var(--panel-2)] px-3 py-1 text-[12.5px] text-[var(--text-secondary)]">
              {host || "Opening…"}
            </div>
          </div>
          <div className="relative min-h-0 bg-[var(--panel-2)]">
            <canvas
              ref={canvas}
              width={initial.width}
              height={initial.height}
              tabIndex={0}
              aria-label="Live browser. Click here to type into the page."
              className={`mx-auto block max-h-[calc(100dvh-230px)] max-w-full outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--accent)] ${
                state.interactive && !ended ? "" : "cursor-not-allowed"
              } ${ended ? "opacity-40" : ""}`}
              onMouseDown={(e) => {
                e.currentTarget.focus();
                send({ t: "down", ...at(e.clientX, e.clientY), b: e.button, n: e.detail });
              }}
              onMouseUp={(e) => send({ t: "up", ...at(e.clientX, e.clientY), b: e.button, n: e.detail })}
              onMouseMove={(e) => {
                const now = Date.now();
                if (now - lastMove.current < 40) return;
                lastMove.current = now;
                send({ t: "move", ...at(e.clientX, e.clientY) });
              }}
              onContextMenu={(e) => e.preventDefault()}
              onKeyDown={(e) => {
                const msg = keyMessage(e.nativeEvent);
                if (!msg) return;
                e.preventDefault();
                send(msg);
              }}
              onPaste={(e) => {
                e.preventDefault();
                const text = e.clipboardData.getData("text");
                if (text) send({ t: "text", s: text });
              }}
            />
            {!hasFrame && !ended ? (
              <div className="absolute inset-0 flex items-center justify-center gap-2 bg-[var(--panel)] text-sm text-[var(--muted)]">
                <Loader2 size={16} className="animate-spin" /> Opening the browser
              </div>
            ) : null}
          </div>
          {state.interactive && !ended ? (
            <form
              className="flex items-center gap-2 border-t border-[var(--border)] p-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (typed) send({ t: "text", s: typed });
                setTyped("");
              }}
            >
              <input
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
                autoComplete="off"
                spellCheck={false}
                aria-label="Text to send to the page"
                placeholder="On a phone? Tap a field above, type here, then send"
                className="min-w-0 flex-1 rounded-lg border border-[var(--border)] bg-[var(--panel)] px-3 py-1.5 text-[13px] placeholder:text-[var(--muted)] focus:border-[var(--accent)] focus:outline-none"
              />
              <Button size="sm" variant="secondary" type="submit" disabled={!typed}>
                Send
              </Button>
              <Button size="sm" variant="ghost" type="button" onClick={() => send({ t: "key", k: "Enter" })}>
                Enter
              </Button>
            </form>
          ) : null}
        </div>
      </div>
      {state.purpose === "login" && !ended ? (
        <p className="flex items-center justify-center gap-1.5 px-4 pb-4 text-center text-[12px] text-[var(--muted)]">
          <ShieldCheck size={13} className="shrink-0" />
          Your password goes straight to the site and is never stored. Use email and password: “Continue with Google” usually refuses this browser.
        </p>
      ) : null}
    </div>
  );
}
