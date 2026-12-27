import type { Metadata } from "next";
import LegalDoc from "@/components/site/LegalDoc";

export const metadata: Metadata = {
  title: "Cookie notice",
  description: "Every cookie and browser setting Skept stores, by name. There are no tracking cookies.",
};

// Keep in step with backend/app/core/security.py, app/api/auth.py and the localStorage keys in this app.
const TEXT = `
## The short version

Skept uses cookies to keep you signed in and to protect your account. It remembers a few display choices in your browser. It doesn't use advertising, analytics or social media cookies.

If you only read the public pages and don't sign in, we don't set any cookies.

## Cookies we set

These are all first-party and strictly necessary. Skept can't sign you in without them.

| Name | What it does | Lasts |
| --- | --- | --- |
| \`access_token\` | Proves you're signed in. Page scripts can't read it. | 1 hour, renewed while you use Skept |
| \`refresh_token\` | Renews your sign-in so you don't have to enter your password each hour. Page scripts can't read it. | 30 days |
| \`csrf_token\` | Stops other websites from sending requests as you. | 30 days |

They're removed when you sign out.

If we turn on sign-in with Google or GitHub, short-lived cookies named \`oauth_state\` and \`oauth_code_verifier\` (and variants of those names) will protect that sign-in. They last up to 10 minutes.

## Settings kept in your browser

These use your browser's local storage. They stay on your device until you clear them.

| Name | What it remembers |
| --- | --- |
| \`skept:sidebar_collapsed\` | Whether the sidebar is folded |
| \`skept:pinned_conversations\` | Conversations you pinned |
| \`skept:projects:view\` | Grid or list view for projects |
| \`skept:project:fav:…\` and \`skept:project:arch:…\` | Projects you marked as favourite or archived |
| \`skept:firstRunHintDismissed\` | That you closed the welcome hint |
| \`language\`, \`defaultPolicy\`, \`privacy\`, \`notifications\`, \`prefs\` | Choices you saved in Settings |

These two use session storage and disappear when you close the tab:

| Name | What it remembers |
| --- | --- |
| \`skept:intro-seen\` | That the home page intro has played |
| \`skept:pendingPrompt\` | The task you typed on the home page, so it's waiting after you sign up |

## Why there's no cookie banner

Consent banners are for cookies that aren't needed to run a site, such as advertising and analytics. We don't use any, so there's nothing to accept or refuse. If we ever add one, we'll ask you first and it will stay off until you agree.

## How to remove them

Sign out to remove the sign-in cookies. To remove everything, clear the data for this site in your browser's privacy settings. You'll need to sign in again, and your display choices will reset.

If you block cookies for this site, the public pages still work but signing in won't.

## Other websites

Links to other sites, such as Claude or ChatGPT from our guide, take you to services with their own cookies and policies. Nothing from them loads on our pages.

## Questions

Read the [privacy policy](/privacy) for how we handle personal data, or [contact us](/contact?topic=privacy).
`;

export default function CookiesPage() {
  return (
    <LegalDoc
      doc="cookies"
      intro="Everything Skept stores in your browser, by name, and what it's for."
      markdown={TEXT}
    />
  );
}
