import type { Metadata } from "next";
import SocialHub from "@/components/social/SocialHub";

export const metadata: Metadata = { title: "Social hub", robots: { index: false } };

export default function SocialHubPage() {
  return <SocialHub />;
}
