# Skept Design System (binding for all frontend work)

## Brand
- Name: **Skept**. Tagline: "We challenge your blind loyalty towards AIs."
- Accent: electric blue `#2f6bff` dark / `#1f5bff` light (hover `#4b80ff` / `#1749d6`), used for primary buttons, active nav, links and focus rings.
- Glow is allowed only behind the mascot and in hero/landing sections (`.hero-glow`, radial accent at low opacity). No purple tints, no emoji nav, no cards-in-cards.
- Radius: 10px controls, 14px cards, 16px (rounded-2xl) for large interactive tiles and the composer.

## Theme
- CSS variables on `:root` (dark default) + `:root.light`. Toggle via `document.documentElement.classList`, persisted in localStorage, `next-themes`-free (no new deps unless needed).
- Tokens live in `frontend/app/globals.css` (single source of truth): `--bg`, `--sidebar`, `--panel`, `--panel-2`, `--border`, `--border-strong`, `--hover`, `--text`, `--text-secondary`, `--muted`, `--accent*`, status colors, shadows, and `--chart-1..5`.
- Dark: deep navy, bg `#070b14`, panel `#0e1424`, border `#1c2438`, text `#eef2fb`.
- Light: bg `#f6f8fc`, panel `#ffffff`, border `#e2e7f0`, text `#0b1220`.
- Charts use `--chart-1..5` in fixed order (validated categorical palette with separate dark and light steps), with a legend and labels, never color alone.
- Tailwind: keep utility classes but reference vars via arbitrary values (e.g. `bg-[var(--panel)]`); define `--panel` etc. in globals.css. Do not rewrite every file — new/edited UI uses vars; legacy gray-800 panels acceptable until touched.

## Typography
- Inter Variable (self-hosted via `@fontsource-variable/inter`), falling back to the system stack. Base 14px app, 15-16px reading. Headings tight tracking, font-semibold max (no black weights in body).
- Mono for code/ids: `ui-monospace, SFMono-Regular, Menlo, monospace`.

## App shell
- Left sidebar 264px, collapsible to 64px icons; sections: New task, Search, Recent (pins first), Projects, Model explorer, Usage, Settings; bottom: org switcher + account. Admin link visible only when `me.is_admin`.
- Main column max-width 780px for chat/reading; dashboards full width.
- Right details panel (executions): 320px, collapsible, hidden by default on <lg.

## Components (frontend/components/ui)
- Button (primary/ghost/danger, sizes sm/md), Input, Select, Card (flat, 1px border, no shadow), Badge (evidence + status only), EmptyState (mascot snake-case optional), Spinner, ErrorBanner, Tabs, Dialog (confirm for deletes).
- EvidenceBadge already exists — keep + light-mode safe.

## Mascot
- Owner-supplied owl turnaround sheet, cut out to transparent WebP: `public/brand/owl-full.webp` (full-body front) and `public/brand/owl-head.webp` (head close-up). Favicon: `app/icon.png`.
- `<Mascot size variant>` (`components/chat/Mascot.tsx`) and `<Logo>` (`components/brand/Logo.tsx`). Sizes up to 64px use the head and larger sizes use the full body.
- Use in: logo/wordmark, landing hero, login panel, chat welcome, assistant avatar, empty states and 404/error pages.
- Do not generate new mascot art with AI image tools; derive from the owner's sheet.

## Accessibility / motion
- Contrast AA; focus-visible rings; keyboard: `/` focuses composer, Esc closes panels, Ctrl+Enter sends. Animations: 120ms ease opacity/translate only.
