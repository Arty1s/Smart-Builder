"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { social, type Due, type DueItem } from "@/lib/social";

const REFRESH_MS = 60_000;

const NONE: Due = { posts: [], newsletters: [] };
const KINDS = ["posts", "newsletters"] as const;
const keys = (due: Due) => new Set(KINDS.flatMap((k) => due[k].map((i) => `${k}-${i.id}`)));

function notify(kind: (typeof KINDS)[number], item: DueItem) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  try {
    // The tag keeps several open Skept tabs from each showing their own copy.
    const n = new Notification(kind === "posts" ? "Time to post" : "Time to send the newsletter", {
      body: item.text || "It is ready in the social hub.",
      tag: `skept-${kind}-${item.id}`,
    });
    n.onclick = () => {
      window.focus();
      window.location.assign("/admin/social");
    };
  } catch {
    // Chrome on Android only allows notifications from a service worker; the badge still shows.
  }
}

/** Posts and newsletters waiting for a person, refreshed every minute. Empty for anyone who is not a platform admin. */
export function useDue(): Due {
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const [due, setDue] = useState<Due>(NONE);

  useEffect(() => {
    if (!isAdmin) {
      setDue(NONE);
      return;
    }
    let live = true;
    let known: Set<string> | null = null;
    const load = async () => {
      try {
        const next = await social.due();
        if (!live) return;
        // Only what became due while Skept was open: the badge covers the rest.
        for (const kind of KINDS) {
          if (known) next[kind].filter((i) => !known!.has(`${kind}-${i.id}`)).forEach((i) => notify(kind, i));
        }
        known = keys(next);
        setDue(next);
      } catch {
        // not a platform admin, or offline: try again next time
      }
    };
    void load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [isAdmin]);

  return due;
}
