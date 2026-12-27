import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Pricing",
  description: "Skept plans: Basic, Pro and Ultra. Billing is in test mode, so nobody is charged yet.",
};

export default function PricingLayout({ children }: { children: React.ReactNode }) {
  return children;
}
