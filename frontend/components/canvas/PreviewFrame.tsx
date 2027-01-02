"use client";

import { useMemo } from "react";
import { previewDocument, type BuildLanguage } from "@/lib/canvas";

/**
 * Runs someone's code apart from the app. Without allow-same-origin the frame has its own
 * empty origin, so it can't read cookies, storage or the page around it. Never add it.
 */
export default function PreviewFrame({ language, code, title }: { language: BuildLanguage; code: string; title: string }) {
  const doc = useMemo(() => previewDocument(language, code), [language, code]);
  return (
    <iframe
      title={title}
      srcDoc={doc}
      sandbox="allow-scripts allow-forms"
      referrerPolicy="no-referrer"
      className="h-full w-full border-0 bg-white"
    />
  );
}
