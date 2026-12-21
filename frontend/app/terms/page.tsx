import type { Metadata } from "next";
import LegalPage from "@/components/site/legal/LegalPage";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = { title: "Terms of service" };

const operator = LEGAL.entity || LEGAL.operator;

export default function TermsPage() {
  return (
    <LegalPage
      title="Terms of service"
      intro={`These terms are an agreement between you and ${operator} for your use of Skept. By creating an account or using the service, you accept them.`}
      sections={[
        {
          h: "The service",
          p: [
            "Skept analyses your tasks and routes them to third-party AI models, alone or as agent teams, and reports what ran and what it cost. Features, models and providers can change as the AI market changes.",
          ],
        },
        {
          h: "Your account",
          p: [
            "You must give accurate details, keep your login secure and be old enough to form a binding contract where you live. You're responsible for activity on your account, including by people you invite.",
          ],
        },
        {
          h: "Acceptable use",
          p: [
            "Don't use Skept to break the law, infringe others' rights, create malware, harass people, or generate content the underlying AI providers prohibit. Don't try to get around rate limits, plan limits or security controls, or resell the service without our permission. We may suspend accounts that do.",
          ],
        },
        {
          h: "Your content",
          p: [
            "You keep the rights to what you put in and to the answers you receive, to the extent the law and the model providers allow. You give us the permissions we need to run the service, including sending your content to the AI providers that process your tasks.",
          ],
        },
        {
          h: "AI output",
          p: [
            "AI answers can be wrong, incomplete or out of date, even after validation. Check important results before relying on them, especially for legal, medical, financial or safety decisions.",
          ],
        },
        {
          h: "Plans, billing and cancellation",
          p: [
            "Paid plans renew automatically each billing period until you cancel. You can cancel at any time and keep access until the end of the period you've paid for. Prices shown on our site are provisional while Skept is in early access and may change; we'll tell you before a change affects your plan.",
          ],
        },
        {
          h: "Free trial runs",
          p: [
            "Trial answers on our homepage are limited in number and length, use free models and may be unavailable at times.",
          ],
        },
        {
          h: "Availability and changes",
          p: [
            "We aim to keep Skept available but don't guarantee uninterrupted service. Skept is under active development, and we may add, change or remove features.",
          ],
        },
        {
          h: "Liability",
          p: [
            "To the extent the law allows, Skept is provided \"as is\", and our total liability for any claim is limited to the amount you paid us in the 12 months before the claim. Nothing in these terms limits liability that can't be limited by law.",
          ],
        },
        {
          h: "Ending these terms",
          p: [
            "You can close your account at any time. We may suspend or end your access if you break these terms or if we stop offering the service, and we'll give notice where reasonable.",
          ],
        },
        {
          h: "General",
          p: [
            LEGAL.governingLaw
              ? `These terms are governed by the laws of ${LEGAL.governingLaw}.`
              : "These terms are governed by the laws of the country where the operator of Skept is established.",
            "If we update these terms, we'll change the date at the top and tell you about significant changes before they take effect.",
          ],
        },
      ]}
    />
  );
}
