import type { Metadata } from "next";
import JoinProject from "@/components/share/JoinProject";

export const metadata: Metadata = { title: "Project invite", robots: { index: false, follow: false } };

export default function JoinPage({ params }: { params: { token: string } }) {
  return <JoinProject token={params.token} />;
}
