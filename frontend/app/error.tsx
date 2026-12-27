"use client";

import Link from "next/link";
import { useEffect } from "react";
import Mascot from "@/components/chat/Mascot";
import "./landing.css";
import "./site.css";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    // eslint-disable-next-line no-console
    console.error(error);
  }, [error]);

  return (
    <div className="lx sx-full">
      <div>
        <Mascot size={180} alt="" />
        <h1 className="lx-h2 mt-8">This page broke.</h1>
        <p className="lx-sub">
          Try loading it again. If it keeps happening, <Link href="/contact?topic=bug" className="sx-link">tell us</Link> what
          you were doing.
        </p>
        <div className="sx-end-row justify-center">
          <button type="button" onClick={() => reset()} className="lx-btn lx-btn-primary">Try again</button>
          <Link href="/" className="lx-btn lx-btn-ghost">Go to the home page</Link>
        </div>
      </div>
    </div>
  );
}
