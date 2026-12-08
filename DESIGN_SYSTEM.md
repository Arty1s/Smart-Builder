# Skept Design System (binding for all frontend work)

## Brand
- Name: **Skept**. Tagline: "We challenge your blind loyalty towards AIs."
- Accent: royal blue `#2f4bff` (hover `#1f3ae0`), used sparingly: primary buttons, active nav, links, focus rings.
- Never: gradients, glows, purple tints, emoji nav, cards-in-cards, rounded-3xl everywhere (radius: 8px controls, 10px panels max).

## Theme
- CSS variables on `:root` (dark default) + `:root.light`. Toggle via `document.documentElement.classList`, persisted in localStorage, `next-themes`-free (no new deps unless needed).
- Dark: bg `#0b0d12` (zinc-950-ish), panel `#12151c`, border `#23262f`, text `#e8eaf0`, muted `#9aa0ae`.
- Light: bg `#f7f8fa`, panel `#ffffff`, border `#e4e7ee`, text `#14161c`, muted `#5b6170`.
- Tailwind: keep utility classes but reference vars via arbitrary values (e.g. `bg-[var(--panel)]`); define `--panel` etc. in globals.css. Do not rewrite every file — new/edited UI uses vars; legacy gray-800 panels acceptable until touched.

## Typography
- System stack: `-apple-system, Inter, Segoe UI, Roboto, sans-serif`. Base 14px app, 15-16px reading. Headings tight tracking, font-semibold max (no black weights in body).
- Mono for code/ids: `ui-monospace, SFMono-Regular, Menlo, monospace`.

## App shell
- Left sidebar 264px, collapsible to 64px icons; sections: New task, Search, Recent (pins first), Projects, Model explorer, Usage, Settings; bottom: org switcher + account. Admin link visible only when `me.is_admin`.
- Main column max-width 780px for chat/reading; dashboards full width.
- Right details panel (executions): 320px, collapsible, hidden by default on <lg.

## Components (frontend/components/ui)
- Button (primary/ghost/danger, sizes sm/md), Input, Select, Card (flat, 1px border, no shadow), Badge (evidence + status only), EmptyState (mascot snake-case optional), Spinner, ErrorBanner, Tabs, Dialog (confirm for deletes).
- EvidenceBadge already exists — keep + light-mode safe.

## Mascot
- New file `frontend/public/skept-owl.svg`: simple flat owl — white/graphite feathers, blue aviator goggles, dark hoodie with royal-blue trim, blue sneakers. Flat, minimal, works at 24px and 160px. Use in: landing hero (small), login, chat empty state, 404/empty states. Nowhere else.

## Accessibility / motion
- Contrast AA; focus-visible rings; keyboard: `/` focuses composer, Esc closes panels, Ctrl+Enter sends. Animations: 120ms ease opacity/translate only.
