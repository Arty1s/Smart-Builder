import type { Metadata } from "next";
import Link from "next/link";
import { Plus } from "lucide-react";
import SitePage, { SiteHero } from "@/components/site/SitePage";

export const metadata: Metadata = {
  title: "FAQ",
  description: "Short answers about how Skept picks models, what it costs and what happens to your data.",
};

const GROUPS = [
  {
    title: "How it works",
    items: [
      {
        q: "What is Skept?",
        a: "A workspace in front of many AI models. You describe a task, and Skept picks the model that fits it for quality, cost and speed, runs it, and shows you what ran and what it cost.",
      },
      {
        q: "How does Skept choose a model?",
        a: "It works out the type of task, how hard it is and which abilities it needs, then scores the available models against that. The run's page shows the reason for the pick and the models it was compared with.",
      },
      {
        q: "Can I choose the model myself?",
        a: "Yes. Switch the routing menu beside the send button to Manual. You can also stay on automatic and tell Skept to favour quality, low cost or speed.",
      },
      {
        q: "Does Skept have its own AI model?",
        a: "No. The answers come from third-party models. Skept decides which one to use and checks the result.",
      },
      {
        q: "What is an agent team?",
        a: "Several AI roles working on one job, such as a planner, a developer and a reviewer. The roles can share one model or use different ones. Teams run through the API today and need the Pro or Ultra plan.",
      },
      {
        q: "Can the answers be wrong?",
        a: "Yes. Skept checks results, but AI models make mistakes that checks can miss. Review anything important, especially legal, medical, financial or safety matters.",
      },
      {
        q: "Is it finished?",
        a: "No, it's in early access. The core works and some parts are still being built. The guide lists what Skept can't do yet, so you can check before you rely on it.",
      },
    ],
  },
  {
    title: "Cost",
    items: [
      {
        q: "Do I have to pay?",
        a: "Not now. Billing is in test mode, so no plan charges you. We'll tell you before that changes.",
      },
      {
        q: "What will the plans cost?",
        a: "We expect €9.99, €19.99 and €39.99 a month for Basic, Pro and Ultra. These prices may change before billing starts.",
      },
      {
        q: "Will Skept save me money?",
        a: "It can, because small tasks don't need the most expensive model. We don't promise a figure. Cost comparisons are estimates, and each one shows its assumptions.",
      },
    ],
  },
  {
    title: "Using it",
    items: [
      {
        q: "Can I upload files?",
        a: "Yes, to a project. Files can be up to 10 MB and keep their earlier versions. Tasks in the project use text files automatically. PDF, Word and image files are stored but can't be read yet.",
      },
      {
        q: "Does it remember what I said earlier?",
        a: "Yes, within a chat. Follow-ups like \"make it shorter\" work. Chats don't share what you said with each other, but chats in a project share its instructions and files.",
      },
      {
        q: "Can it search the web?",
        a: "Not yet. Answers come from what the model already knows and what you put in your message.",
      },
      {
        q: "Does it connect to other tools?",
        a: "You can run tasks from your own Telegram bot, and connect a web API or an MCP server. Agents can't call those tools during a task yet. GitHub, Discord, Google and Slack are planned.",
      },
      {
        q: "Is there an API?",
        a: "Yes. Create a key in Settings, start a run with one request and follow its progress live. The guide has a working example.",
      },
      {
        q: "Can my own AI assistant help me use Skept?",
        a: "Yes. The guide has a button that copies it for your assistant, and a plain-text version it can read from the web.",
      },
    ],
  },
  {
    title: "Your data",
    items: [
      {
        q: "Who sees my prompts?",
        a: "The provider of the model that runs your task receives the prompt. Other customers can't see your work. The people who run Skept can access stored data when they need to fix a problem or answer a request from you.",
      },
      {
        q: "Do you train AI on my work?",
        a: "Skept doesn't. Ratings you give only affect which models get picked. AI providers follow their own terms, and the free models behind the home page trial may learn from what you type there.",
      },
      {
        q: "Is my data kept safe?",
        a: "Passwords are hashed, connection secrets are encrypted, and each account can only reach its own organisation's data. No service is perfectly secure, so don't put passwords or keys in your prompts.",
      },
      {
        q: "What happens when I delete a chat?",
        a: "It disappears from your workspace. The record of each run, including its prompt and result, stays until you ask us to remove it.",
      },
      {
        q: "How do I delete my account?",
        a: "Send us a message from the contact page, choose \"Privacy or my data\" and use the email address on your account.",
      },
    ],
  },
];

export default function FaqPage() {
  return (
    <SitePage>
      <SiteHero title="Fair questions.">
        Short answers here. The <Link href="/guide" className="sx-link">guide</Link> has the detail, and you can{" "}
        <Link href="/contact" className="sx-link">ask us</Link> anything it misses.
      </SiteHero>
      {GROUPS.map((g) => (
        <section key={g.title} className="sx-split">
          <h2 className="sx-h3">{g.title}</h2>
          <div className="sx-faq">
            {g.items.map((f) => (
              <details key={f.q}>
                <summary>
                  {f.q}
                  <Plus size={20} aria-hidden="true" />
                </summary>
                <p>{f.a}</p>
              </details>
            ))}
          </div>
        </section>
      ))}
    </SitePage>
  );
}
