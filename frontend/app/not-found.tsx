import Link from "next/link";
import Mascot from "@/components/chat/Mascot";
import "./landing.css";
import "./site.css";

export default function NotFound() {
  return (
    <div className="lx sx-full" data-public-page>
      <div>
        <Mascot size={220} alt="" priority />
        <h1 className="lx-h2 mt-8">We doubt this page exists.</h1>
        <p className="lx-sub">The address may be mistyped, or the page may have moved.</p>
        <div className="sx-end-row justify-center">
          <Link href="/" className="lx-btn lx-btn-primary">Go to the home page</Link>
          <Link href="/guide" className="lx-btn lx-btn-ghost">Read the guide</Link>
        </div>
      </div>
    </div>
  );
}
