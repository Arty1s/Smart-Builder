"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { social, type DuePost } from "@/lib/social";

const REFRESH_MS = 60_000;

function notify(post: DuePost) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  try {
    // The tag keeps several open Skept tabs from each showing their own copy.
    const n = new Notification("Time to post", { body: post.text || "A scheduled post is ready.", tag: `skept-social-${post.id}` });
    n.onclick = () => {
      window.focus();
      window.location.assign("/admin/social");
    };
  } catch {
    // Chrome on Android only allows notifications from a service worker; the badge still shows.
  }
}

/** Posts waiting for a person, refreshed every minute. Empty for anyone who is not a platform admin. */
export function useDuePosts(): DuePost[] {
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const [posts, setPosts] = useState<DuePost[]>([]);

  useEffect(() => {
    if (!isAdmin) {
      setPosts([]);
      return;
    }
    let live = true;
    let known: Set<number> | null = null;
    const load = async () => {
      try {
        const next = (await social.due()).posts;
        if (!live) return;
        // Only what became due while Skept was open: the badge covers the rest.
        if (known) next.filter((p) => !known!.has(p.id)).forEach(notify);
        known = new Set(next.map((p) => p.id));
        setPosts(next);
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

  return posts;
}
