import { redirect } from "next/navigation";

// The marketing landing page has been retired: this local build opens
// straight into the workspace. The public marketing pages remain at
// /pricing and /faq.
export default function Home() {
  redirect("/chat");
}
