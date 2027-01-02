import type { Metadata } from "next";
import LegalDoc from "@/components/site/LegalDoc";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Privacy policy",
  description: "What Skept collects, why, which AI providers see your prompts, and how to get your data removed.",
};

const who = LEGAL.entity
  ? `Skept is operated by ${LEGAL.entity}, which is responsible for your personal data.`
  : "Skept is run by a small independent team, and that team is responsible for your personal data. It isn't a registered company yet. When that changes, we'll put the company's name and address here.";
const email = LEGAL.email ? ` or email [${LEGAL.email}](mailto:${LEGAL.email})` : "";

const TEXT = `
## Who we are

${who}

For anything about your data, use the [contact page](/contact?topic=privacy)${email}.

## What we collect

| Data | Examples | Where it comes from |
| --- | --- | --- |
| Account | Email address, name if you give one, a hashed password, your plan | You, when you register |
| Your content | Prompts, project files, instructions, memory documents, and the results models return | You, when you use Skept |
| Run records | Models used, tokens, cost, timing, checks, errors | Created by Skept for each run |
| Feedback | Ratings and comments on answers | You, if you choose to |
| Connections | Settings and secrets for a Telegram bot, API or MCP server, and messages sent to a linked bot | You, if you connect one |
| Security data | IP address, browser type, sign-in times, a log of account actions | Your browser and our server |
| Newsletter | Your email address, and when you signed up, confirmed or left | You, if you sign up for it |
| Messages to us | Your email, name if you give one, and what you write | You, through the contact form or Report a problem |

If you try the box on the home page without an account, we process your prompt to answer it and use your IP address to limit the number of trials. We don't store trial prompts in our database.

Please don't put sensitive personal data in prompts, such as health details, ID numbers or passwords. If you include other people's data, make sure you're allowed to.

## Why we use it

| Purpose | Legal basis (where GDPR or similar law applies) |
| --- | --- |
| Run your tasks, keep your projects and show your receipts | Our contract with you |
| Manage your account, plan and limits | Our contract with you |
| Keep Skept secure, prevent abuse and fix problems | Our legitimate interest in a safe, working service |
| Improve which models get picked, using ratings and run results | Our legitimate interest in better routing |
| Send you the newsletter | Your consent, which you can take back in every email |
| Reply to your messages | Our legitimate interest, or steps you ask us to take |
| Meet legal duties | Legal obligation |

We don't use your data for advertising, and we don't train AI models on your content.

Skept picks AI models automatically. It doesn't make automated decisions about you that have legal or similarly serious effects.

## Who receives it

**AI providers.** To run a task, Skept sends your prompt to the provider or gateway that offers the chosen model. Recent messages from the same chat go with it, and in a project so do its instructions, description, and text files or memory documents. The provider handles all of this under its own terms and privacy policy. The run's page shows which model was used.

**The home page trial.** Trial prompts go to a free model through OpenCode. The model's provider may use them to improve its models, so don't put anything private in a trial.

**People you share with.** People you invite to a project see its chats, files, instructions and the names of others in it. They see your name, and a project's owner also sees their collaborators' email addresses. Anyone with a public link you make can see what it shows, without your name, until you switch it off.

**Services you connect.** If you connect Telegram, an API or an MCP server, Skept exchanges data with it to do what you set up.

**Hosting.** Skept runs on a server rented from a hosting provider, which stores the data on our behalf.

**Our team.** The people who run Skept can see account and usage information, and can access stored content when they need to fix a problem, stop abuse or answer your request.

**Authorities.** We share data if the law requires it.

We don't sell personal data. If Skept becomes a company or changes hands, your data would move to the new operator under this policy, and we'd tell you.

## Data in other countries

AI providers and hosting companies may process data outside your country, including in the United States. Where the law requires safeguards for those transfers, we rely on the ones the provider offers, such as standard contractual clauses.

## How long we keep it

| Data | Kept for |
| --- | --- |
| Account and content | Until you delete it or ask us to close your account |
| Run records, including the prompt and result | Until you ask us to remove them or close your account |
| Connections and their secrets | Until you remove the connection |
| Security data | As long as we need it to protect accounts and investigate problems |
| Newsletter address | Until you ask us to delete it. If you unsubscribe, we keep the address marked as unsubscribed so we don't email you by mistake |
| Contact messages and problem reports | Until your question is settled and we no longer need the record |

Deleting a conversation or project removes it from your workspace. It doesn't delete the records of the runs you made in it. If you want those gone too, [ask us](/contact?topic=privacy).

Copies in backups can last a little longer than the original.

## Your rights

Depending on where you live, you can ask us to:

- give you a copy of your personal data
- correct it
- delete it
- limit how we use it, or object to a use
- move it to another service

There's no self-service button for these yet. Use the [contact page](/contact?topic=privacy) and write from the email address on your account, so we can confirm it's you. We don't charge for this. We aim to answer within one month.

You can also complain to the data protection authority where you live.

## How we protect it

- Passwords are hashed, so we can't read them.
- Secrets for connected services are encrypted before they're stored.
- Your data is separated from other customers' data by organisation.
- Connections to the site use HTTPS.

No service is perfectly secure. If a breach puts you at risk, we'll tell you and the authorities as the law requires.

## Children

Skept isn't meant for anyone under 16. If you think a child has given us personal data, tell us and we'll delete it.

## Changes to this policy

When we change this policy, we update the version and date at the top. If a change affects you in a significant way, we'll tell you in the app or by email before it applies.
`;

export default function PrivacyPage() {
  return (
    <LegalDoc
      doc="privacy"
      intro="Skept sends your tasks to AI models made by other companies. This page explains what we collect, who sees it and what you can ask us to do."
      markdown={TEXT}
    />
  );
}
