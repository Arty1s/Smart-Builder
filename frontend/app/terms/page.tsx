import type { Metadata } from "next";
import LegalDoc from "@/components/site/LegalDoc";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Terms of service",
  description: "The rules for using Skept, what we're responsible for and what you are.",
};

const who = LEGAL.entity
  ? `Skept is operated by ${LEGAL.entity}.`
  : "Skept is run by a small independent team and isn't a registered company yet. When a company takes over, we'll name it here and tell you, and these terms will continue with that company.";
const law = LEGAL.governingLaw
  ? `These terms are governed by the laws of ${LEGAL.governingLaw}. You also keep any protection that the consumer law of your own country gives you.`
  : "We'll name the governing law here once Skept is registered. Until then, nothing in these terms takes away the protection that the consumer law of your own country gives you.";

const TEXT = `
## Who these terms are between

These terms are between you and the people who run Skept ("Skept", "we" or "us"). ${who}

By creating an account or using Skept, you accept these terms. If you use Skept for an organisation, you confirm that you're allowed to accept them on its behalf.

## What Skept does

Skept reads your task, chooses AI models made by other companies, runs them and shows you what ran and what it cost. The models available can change at any time. The [guide](/guide) describes what works today and what doesn't.

Skept is in early access. Expect unfinished parts, changes and occasional faults, and keep your own copy of anything important.

## Your account

- You must be at least 16, and old enough to agree to a contract where you live.
- Give a real email address. It's how we confirm that a request comes from you.
- Keep your password and API keys private. You're responsible for what happens through your account.
- Tell us quickly if you think someone else has got in.

## What you can't do

Don't use Skept to:

- break the law or help someone else break it
- harm, threaten, harass or deceive people
- create sexual content involving minors
- make malware, or get into systems you don't have permission to access
- use other people's work or personal data without the right to do so
- send spam or pretend to be someone else
- get around limits, plans or security, or overload the service
- resell access to Skept without our written agreement
- do anything that the provider of the model you're using prohibits

If you find a security problem, please [report it to us](/contact?topic=bug) and give us time to fix it before telling others.

## Your content

You keep your rights in what you put into Skept. As far as the law and the model provider's terms allow, you also own the results.

You allow us to store and process your content, and to send it to AI providers and the services you connect, so that Skept can do what you ask. That permission ends when the content is deleted, except for copies we need to keep by law or that remain in backups for a short time.

AI models can give similar answers to different people, so your results may not be unique.

## AI answers can be wrong

Results can be inaccurate, incomplete, out of date or biased, even after Skept has checked them. Review them before you rely on them. Don't use them as your only basis for legal, medical, financial, employment or safety decisions.

Cost comparisons and savings figures are estimates.

## Plans and payment

Billing is in test mode. Choosing a plan doesn't charge you, and prices on the site are provisional.

Before we start charging, we'll tell you the final prices and terms, and you'll have to agree before you pay anything. A plan you chose in test mode won't become a paid plan by itself.

Limits apply to every plan, including limits on how much you can run.

## Free trial on the home page

You can try Skept without an account. Trials use free models, are limited in number and may be unavailable. Don't enter private information, because the model's provider may use trial prompts to improve its models.

## Connected services

If you connect Telegram, an API or an MCP server, you must be allowed to use it, and its own terms apply. You're responsible for the access you give Skept, including permission to make changes.

## Changes and interruptions

We may add, change or remove features. Skept may be unavailable during updates or because of faults, including faults at AI providers. We don't promise a level of uptime during early access.

If we plan to close Skept, we'll give you reasonable notice so you can save your work.

## Suspending or closing accounts

You can stop using Skept at any time. To close your account, [send us a message](/contact?topic=account).

We may suspend or close an account that breaks these terms, puts others at risk or must be closed by law. Unless it's urgent or the law prevents it, we'll tell you why and let you respond.

## Our responsibility to you

We provide Skept "as is" while it's in early access. As far as the law allows, we don't give any guarantee beyond what these terms say.

As far as the law allows, we aren't responsible for indirect losses, lost profit or lost data. Our total responsibility for any claim is limited to what you paid us in the 12 months before it.

These limits don't apply to anything that can't be limited by law, such as fraud, or death or injury caused by negligence.

## Law and disputes

${law}

If something goes wrong, please [contact us](/contact) first. Most problems can be solved that way.

## Changes to these terms

When we change these terms, we update the version and date at the top. We'll tell you about significant changes before they apply. If you don't agree, you can stop using Skept and ask us to close your account.
`;

export default function TermsPage() {
  return (
    <LegalDoc
      doc="terms"
      intro="The rules for using Skept, written to be read. They apply together with the privacy policy."
      markdown={TEXT}
    />
  );
}
