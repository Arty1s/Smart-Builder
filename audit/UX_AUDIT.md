# UX Audit — developers, marketers, business owners
Basis: Agent 4 journey walkthroughs + fixes verified by build/tests/live API.

## Developer journey — GOOD
Register → project → chat → strategy select → live stages → validated result → artifacts → history. Raw JSON replaced with plain-language progress; routing transparency shows models/why/verification. Gaps closed: sidebar resume works (?conversationId), execution detail defaults to human summary, ProjectChat streams results. Remaining: code blocks always dark theme (intentional, labeled); technical terms (strategy names) explained via descriptions.

## Marketer journey — ACCEPTABLE
Can create content/research tasks without touching orchestration settings; modes read as outcomes ("Quality", "Balanced"); evidence badges have a "what do these mean?" legend. Gaps closed: no fake attachments button, no dead upgrade/settings controls (honest "not available yet"), pricing CTAs honest about no checkout. Remaining: no side-by-side flagship comparison in-product (needs real models); benchmark numbers are mock-guarded, never presented as wins.

## Business owner journey — ACCEPTABLE
Landing explains the value prop in plain language; pricing provisional and labeled; subscription state visible; monthly reports show measured-only figures with unknown states. Gaps closed: settings no longer exposes endpoints as copy; savings only with defined baseline. Remaining: no purchase path (billing decision needed); first-run hint added but onboarding is still thin.

## Friction removed this audit
Dead buttons (attachments), dead settings controls, login bounce loop, silent composer draft loss, duplicate empty states, alert()/confirm() dialogs, unauthorized settings calls, N+1 dashboard fan-out, SSE-as-JSON breakage, enumeration-prone register message, jargon in login/settings/pricing.

## Still awkward (honest)
First-run onboarding is one hint card; no guided tour. Mobile nav is a drawer (functional, not delightful). The "/" shortcut still steals focus globally. Touch targets on dense icon rows are desktop-sized.
