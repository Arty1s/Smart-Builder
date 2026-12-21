import type { Metadata } from "next";
import LegalPage from "@/components/site/legal/LegalPage";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = { title: "Privacy policy" };

const contact = LEGAL.email ? `by email at ${LEGAL.email}` : "through your account settings or our support channel";

export default function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy policy"
      intro="Skept routes your tasks to third-party AI models. This page explains what we collect, why, who we share it with and the choices you have."
      sections={[
        {
          h: "What we collect",
          p: [
            [
              "Account details: your name, email address and a hashed password, or the profile your Google or GitHub sign-in shares with us.",
              "Your content: the prompts, files and project data you send, and the answers models return.",
              "Usage and receipts: which models ran, tokens used, cost, timing and validation results for each run.",
              "Feedback you choose to give, such as ratings on answers.",
              "Technical data: IP address, browser type and logs needed to keep the service secure and working.",
            ],
          ],
        },
        {
          h: "How we use it",
          p: [
            [
              "To run your tasks: analyse them, pick models, execute them and show you a receipt.",
              "To improve routing: your ratings and run outcomes tune which models Skept picks. We do not train AI models on your content.",
              "To bill you, enforce plan limits and prevent abuse.",
              "To keep the service secure, fix problems and answer support requests.",
            ],
          ],
        },
        {
          h: "AI providers we share data with",
          p: [
            "To answer a task, Skept sends the relevant prompt and context to the AI provider whose model was picked for that step. Each provider processes it under its own terms and privacy policy. Your receipt shows which models were used.",
            "The free trial on our homepage uses a free model. That model's provider may use trial prompts to improve its models, so don't put private information in a trial run.",
          ],
        },
        {
          h: "Other service providers",
          p: [
            "We use hosting, database, email and payment providers to run Skept. They only process data on our behalf to provide their service. We do not sell your personal data.",
          ],
        },
        {
          h: "Cookies and local storage",
          p: [
            "We use essential cookies to keep you signed in and to protect forms against cross-site request forgery. Your browser also stores a few preferences locally. We don't use advertising cookies.",
          ],
        },
        {
          h: "Security",
          p: [
            "Passwords are hashed, provider API keys are encrypted at rest, and every query is scoped to your organisation so other customers can't see your data. No system is perfectly secure, but we work to protect yours and will tell you about a breach that affects you as the law requires.",
          ],
        },
        {
          h: "How long we keep data",
          p: [
            "We keep your account and content while your account is open. When you delete content or close your account, we delete it from our active systems within a reasonable period, except where we must keep records for legal, tax or security reasons.",
          ],
        },
        {
          h: "Your rights",
          p: [
            `Depending on where you live, you can ask to access, correct, export or delete your personal data, or object to some uses of it. Contact us ${contact}. You can also complain to your local data-protection authority.`,
          ],
        },
        {
          h: "Changes",
          p: [
            "If we change this policy in a meaningful way, we'll update the date at the top and, where appropriate, tell you in the app or by email.",
          ],
        },
      ]}
    />
  );
}
