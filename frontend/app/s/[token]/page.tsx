import type { Metadata } from "next";
import SharedPage from "@/components/share/SharedPage";

// Kept out of search engines: the link is meant for the people it was sent to.
export const metadata: Metadata = { title: "Shared page", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default function Page({ params }: { params: { token: string } }) {
  return <SharedPage token={params.token} />;
}
