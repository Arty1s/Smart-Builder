import React from "react";
import Button from "./Button";

export default function ErrorBanner({
  message,
  onDismiss,
  className = "",
}: {
  message: string;
  onDismiss?: () => void;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={`flex items-start gap-3 rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-700 dark:text-red-300 ${className}`}
    >
      <span className="flex-1">{message}</span>
      {onDismiss && (
        <Button variant="ghost" size="sm" onClick={onDismiss} className="!px-1 !py-0" aria-label="Dismiss">
          ×
        </Button>
      )}
    </div>
  );
}