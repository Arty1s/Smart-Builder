# Skept Design System (binding for all frontend work)

## Brand
- Name: **Skept**. Tagline: "We challenge your blind loyalty towards AIs."
- Accent: electric blue `#2f6bff` dark / `#1f5bff` light (hover `#4b80ff` / `#1749d6`), used for primary buttons, active nav, links and focus rings.
- Gradients: the signed-in app sits on one night-sea video loop and uses one tone, see "Signed-in app skin". No emoji nav, no cards-in-cards.
- Radius: 10px controls, 14px cards, 16px (rounded-2xl) for large interactive tiles and the composer.

## Theme
- CSS variables on `:root` (dark default) + `:root.light`. Toggle via `document.documentElement.classList`, persisted in localStorage, `next-themes`-free (no new deps unless needed).
- Tokens live in `frontend/app/globals.css` (single source of truth): `--bg`, `--sidebar`, `--panel`, `--panel-2`, `--border`, `--border-strong`, `--hover`, `--text`, `--text-secondary`, `--muted`, `--accent*`, status colors, shadows, and `--chart-1..5`.
- Dark: deep navy, bg `#070b14`, panel `#0e1424`, border `#1c2438`, text `#eef2fb`.
- Light: bg `#f6f8fc`, panel `#ffffff`, border `#e2e7f0`, text `#0b1220`.
- Charts use `--chart-1..5` in fixed order (validated categorical palette with separate dark and light steps), with a legend and labels, never color alone.
- Tailwind: keep utility classes but reference vars via arbitrary values (e.g. `bg-[var(--panel)]`); define `--panel` etc. in globals.css. Do not rewrite every file — new/edited UI uses vars; legacy gray-800 panels acceptable until touched.

## Signed-in app skin
- Lives in `frontend/app/app.css`, scoped under `.app` (set by `AppShell` on signed-in routes, and by the sign-in and password pages). The rest of the public site never sees it and stays navy and blue.
- One tone (owner's decision, Jan 2027) for everything except the wave background, which keeps its original night blue: black, white and the greys between. Brightness shows what matters and white is the accent. Red is only for errors, failures and a hovered delete. Do not add hues for categories, statuses or milestones: use icon and wording.
- `.app` overrides the `globals.css` tokens, so use `var(--...)` and never a hex or Tailwind colour. Text on `--accent` or `.btn-primary` is `var(--on-accent)`, not white.
- `SeaBackdrop` (`public/media/sea-loop.mp4`, a seamless 15 s full HD loop, with `sea-loop-small.mp4` for phones, we rendered ourselves with `scripts/render-sea.py`) is the single background: full strength on the chat home, dimmed (`calm`) on pages people read. Reduced-motion and data-saver visitors get the still poster.
- `Card` / `.surface` is neutral glass. Use it by default. `.tile` is a brighter card for headline numbers and choices. Do not use it for everything on a page.
- `.chip-icon` (icon square), `.cover` (project covers), `.meter` (progress) and `.text-aurora` (one phrase or number per page) share the same greys.
- Charts use `--chart-1..5`, which are grey steps here, always with a legend and labels.

## Momentum (levels, streaks, receipts)
- Lives in `frontend/components/progress` and `lib/progress.ts`, fed by `GET /progress/me` and `GET /executions/{id}/receipt`.
- Only real things count: finished runs, real days, the router's own scores. No invented numbers, countdowns, fake activity or loss warnings.
- Celebrate rarely: confetti only for a new level or milestone. Everyday feedback is a ring or bar moving. Motion plays once and is short.
- Streaks forgive one missed day a week, and an empty day is shown empty, never as a failure.
- A run answered by the stand-in always says "Test mode" on its receipt and shows no cost.
- One primary action per tile. The composer stays the first and brightest thing on the home page.

## Typography
- Inter Variable (self-hosted via `@fontsource-variable/inter`), falling back to the system stack. Base 14px app, 15-16px reading. Headings tight tracking, font-semibold max (no black weights in body).
- Mono for code/ids: `ui-monospace, SFMono-Regular, Menlo, monospace`.

## App shell
- Left sidebar 264px, collapsible to 64px icons; sections: New chat, Projects, Explore models, Usage, chat search (Ctrl K), Recent (pins first), Settings; bottom: org switcher + account. Admin link visible only when `me.is_admin`.
- Main column max-width 840px for chat/reading; dashboards full width.
- Right details panel (executions): 320px, collapsible, hidden by default on <lg.

## Components (frontend/components/ui)
- Button (primary/ghost/danger, sizes sm/md), Input, Select, Card (flat, 1px border, no shadow), Badge (evidence + status only), EmptyState, Spinner, ErrorBanner, Tabs, Dialog (confirm for deletes).
- EvidenceBadge already exists — keep + light-mode safe.

## Mascot
- Owner-supplied owl turnaround sheet, cut out to transparent WebP: `public/brand/owl-full.webp` (full-body front) and `public/brand/owl-head.webp` (head close-up). Favicon: `app/icon.png`.
- `<Mascot size variant>` (`components/chat/Mascot.tsx`) and `<Logo>` (`components/brand/Logo.tsx`). Sizes up to 64px use the head and larger sizes use the full body.
- Signed-in app: the logo only. No mascot on the chat home, replies, empty states or 404/error pages (owner's decision, Dec 2026).
- Public site: landing and about may use the mascot; the login page shows the logo only.
- Do not generate new mascot art with AI image tools; derive from the owner's sheet.

## Accessibility / motion
- Contrast AA; focus-visible rings; keyboard: `/` focuses composer, Esc closes panels, Ctrl+Enter sends. Animations: 120ms ease opacity/translate only.
