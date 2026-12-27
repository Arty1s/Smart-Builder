"use client";

import React, { useEffect, useState } from "react";
import { Bell, BellOff, BellRing } from "lucide-react";
import Button from "@/components/ui/Button";

/** Turns on desktop reminders for this browser. */
export default function ReminderButton() {
  const [permission, setPermission] = useState<NotificationPermission | null>(null);

  useEffect(() => {
    if (typeof Notification !== "undefined") setPermission(Notification.permission);
  }, []);

  if (!permission) return null;
  if (permission === "default") {
    return (
      <Button variant="secondary" size="sm" onClick={async () => setPermission(await Notification.requestPermission())}>
        <Bell size={14} /> Remind me on this computer
      </Button>
    );
  }
  const on = permission === "granted";
  return (
    <span className="inline-flex items-center gap-1.5 text-[13px] text-[var(--muted)]">
      {on ? <BellRing size={14} /> : <BellOff size={14} />}
      {on ? "Reminders are on while Skept is open" : "Reminders are blocked in your browser settings"}
    </span>
  );
}
