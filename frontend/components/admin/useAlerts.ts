"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { ALERTS_CHANGED, getAlerts, type AlertList } from "@/lib/adminMonitor";

const REFRESH_MS = 60_000;

/** Open alerts, refreshed every minute. Stays null for anyone who is not a platform admin. */
export default function useAlerts(): AlertList | null {
  const { user } = useAuth();
  const isAdmin = !!user?.is_admin;
  const [alerts, setAlerts] = useState<AlertList | null>(null);

  useEffect(() => {
    if (!isAdmin) {
      setAlerts(null);
      return;
    }
    let live = true;
    const load = () =>
      getAlerts()
        .then((a) => live && setAlerts(a))
        .catch(() => {});
    load();
    const t = setInterval(load, REFRESH_MS);
    window.addEventListener(ALERTS_CHANGED, load);
    return () => {
      live = false;
      clearInterval(t);
      window.removeEventListener(ALERTS_CHANGED, load);
    };
  }, [isAdmin]);

  return alerts;
}
