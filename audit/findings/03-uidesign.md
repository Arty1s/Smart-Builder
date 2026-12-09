# UI / Design / Accessibility Audit (Agent 3)

Scope: `frontend/app`, `frontend/components`, `frontend/app/globals.css`, Tailwind config. Static source + token inspection; no live browser screenshots (headless). Contrast computed with WCAG relative-luminance formula.

## Token verification (globals.css)

Dark (`:root`) and light (`:root.light`) tokens **match the approved spec** exactly:
- Dark: bg #101116, sidebar #16181f, text #f5f7fa, accent #4070ff.
- Light: bg #ffffff, sidebar #f5f7fa, text #0b1020, accent #1455ff.

No token drift. Additional semantic tokens (`--panel`, `--composer`, `--border`, `--hover`, `--text-secondary`, `--muted`, `--accent-hover`, `--accent-subtle`) are defined and used widely. Good.

## Contrast (computed)

| Pair | Ratio | Verdict |
|---|---|---|
| Dark: text #f5f7fa on bg #101116 | 17.57 | Pass |
| Dark: text-secondary #a7b0c0 on bg | 8.63 | Pass |
| Dark: muted #788294 on bg | 4.87 | AA (small text) borderline |
| Dark: accent #4070ff on bg | 4.47 | **Fail** small text (AA 4.5) |
| Dark: white on accent #4070ff (primary button) | 4.22 | **Fail** small text |
| Dark: accent-subtle text #4070ff on #1e2740 | 3.51 | **Fail** |
| Light: text #0b1020 on bg #ffffff | 18.93 | Pass |
| Light: muted #64748b on bg | 4.76 | Pass (borderline) |
| Light: accent #1455ff on bg | 5.57 | Pass |
| Light: white on accent #1455ff | 5.57 | Pass |
| Light: accent on subtle #e8efff | 4.83 | Pass (borderline) |

Hardcoded status colors (red-400 #f87171 etc.) generally pass on dark bg (6.8+); gray-500 #6b7280 on dark bg is 3.9 (fail for small text) but mostly used for placeholders/large labels.

## Findings

### UI-001 — Primary button text contrast fails AA in dark theme (P1)
- Evidence: `components/ui/Button.tsx:18` primary variant `bg-[var(--accent)] ... text-white`; computed white #ffffff on dark accent #4070ff = 4.22 (needs 4.5 for small `text-sm` button).
- Root cause: accent blue is too light for white caption text at md size; dark accent #4070ff not darkened for text-on-fill use.
- Fix: darken dark accent fill to #2f55e6-ish or use font-semibold + larger size, or switch button text to off-white with higher contrast; alternatively raise accent to #3366ff? Compute target.

### UI-002 — Accent-as-text on dark bg is below AA (P1)
- Evidence: `globals.css` `--accent: #4070ff`; computed 4.47 on bg #101116. Used as link color in `components/chat/MarkdownContent.tsx` (`[&_a]:text-[var(--accent)]`), active tabs, etc.
- Root cause: accent tuned for fills, not inline text.
- Fix: introduce `--accent-text` (#5a85ff or #6b90ff) for text uses; keep #4070ff for fills/focus rings.

### UI-003 — Accent-subtle text fails contrast (P2)
- Evidence: `components/chat/PromptBar.tsx` research/tools active chips use `bg-[var(--accent-subtle)] text-[var(--accent)]` (#1e2740 bg → 3.51). Sidebar nav subtle same.
- Root cause: subtle bg too dark relative to accent text.
- Fix: lighten subtle bg or use accent-hover text.

### UI-004 — Hardcoded Tailwind colors bypass tokens (P1)
- Evidence: 127 occurrences across 23 files. Key offenders:
  - `components/efficiency/*` (gray-*, indigo-*, purple-*) — `DetailedComparison.tsx`, `EfficiencyReport.tsx`, `EvidenceBadge.tsx`.
  - `app/models/page.tsx` (gray-800/700/400/300) selects and rows.
  - `app/admin/page.tsx` (red-950/900/400) error banner.
  - `app/dashboard/page.tsx` (gray-400/800, yellow-400, red-400).
  - `app/settings/page.tsx` (red-950/900/400).
  - `components/projects/ProjectTypeChip.tsx` (blue/indigo/emerald/amber/pink/cyan/purple-500).
  - `components/efficiency/EvidenceBadge.tsx` (purple/blue/gray light+dark combos).
- Root cause: legacy components not migrated to CSS vars; will not adapt to theme and break light mode.
- Fix: migrate to token-based classes; for status colors use Badge variants already tokenized.

### UI-005 — Hardcoded light-only decoration breaks dark mode (P1)
- Evidence: `components/chat/WelcomeState.tsx:25-33` absolute `background: "#E8EFFF"` glow behind mascot (light blue on dark bg). `components/chat/MarkdownContent.tsx:50` `bg-[#0b0d12]` code block (always dark even in light theme).
- Root cause: fixed hex not theme-aware.
- Fix: use `var(--accent-subtle)` for glow; code block should use `var(--panel)` + border (or keep dark intentionally with a labeled dark code theme).

### UI-006 — Mojibake replacement char in production UI (P2)
- Evidence: `components/efficiency/EfficiencyReport.tsx:209` renders `���` (U+FFFD) between cost range endpoints instead of an en dash.
- Root cause: encoding corruption in source.
- Fix: replace with `–`.

### UI-007 — Dialogs lack focus management (P1)
- Evidence: `components/ui/Dialog.tsx` (no `autoFocus`, no focus trap, no `aria-labelledby`); `app/projects/page.tsx` (3 inline modals) duplicate the same pattern; none trap focus or restore focus on close.
- Root cause: hand-rolled modals.
- Fix: implement focus trap + initial focus + `aria-labelledby` in `Dialog`, and refactor projects page to use it (removes ~90 lines duplicate).

### UI-008 — Form controls lack associated labels (P1)
- Evidence: `app/login/page.tsx` (placeholder-only inputs); `app/settings/page.tsx` Row labels are siblings, not `<label htmlFor>`; `app/admin/page.tsx`, `app/projects/page.tsx` create modal labels without `htmlFor`/`id`.
- Root cause: no form-label discipline.
- Fix: add `id`/`htmlFor` pairs; visually hide if needed.

### UI-009 — Icon-only buttons missing aria-label (P2)
- Evidence: 46 `<button>` tags vs 23 `aria-label` across components. Missing on PromptBar attach/add (disabled but unlabeled? actually labeled "Add"/"Attach"), ProjectCard menu is labeled, but view toggle buttons in `app/projects/page.tsx` are labeled. Missing on many Tabs? `components/ui/Tabs.tsx` buttons have no aria-selected/role.
- Root cause: no lint rule.
- Fix: add aria-label/aria-selected/role="tablist".

### UI-010 — Tabs component not accessible (P2)
- Evidence: `components/ui/Tabs.tsx` (no `role="tablist"`, no `aria-selected`, no keyboard arrow handling).
- Root cause: minimal implementation.
- Fix: add ARIA tab pattern.

### UI-011 — Radius scale violations (P3)
- Evidence: `rounded-3xl` in `PromptBar.tsx:170`; `rounded-2xl` in `CategoryCards.tsx`, `RoutingSelect.tsx`, `MessageList.tsx`, `PromptBar.tsx`; `rounded-xl` widespread. Spec: 8px controls, 10px panels max.
- Root cause: ad-hoc radius.
- Fix: replace rounded-2xl/3xl with rounded-[10px]/rounded-lg; keep rounded-full only for avatars/pills if approved.

### UI-012 — Touch targets below 44px (P3)
- Evidence: `p-1`/`p-1.5` icon buttons in `ProjectCard.tsx` menu, `Sidebar.tsx` conv actions (Pin/Pencil/Trash size 12), `app/projects/[id]/page.tsx` viewport buttons `p-1`.
- Root cause: desktop-first sizing.
- Fix: min 32px on desktop, 44px on touch; use `min-h-8`/`min-w-8`.

### UI-013 — Mobile sidebar not responsive (P2)
- Evidence: `components/layout/Sidebar.tsx` fixed `w-[272px]`/`w-16`; `AppShell.tsx` always renders Sidebar for authed routes; no breakpoint hiding or hamburger.
- Root cause: no mobile nav.
- Fix: hide sidebar below md, add hamburger + overlay drawer.

### UI-014 — Dead/duplicate components (P3)
- Evidence: `components/layout/Shell.tsx` is an unused re-export (only AppShell used); `app/projects/[id]/page.tsx` redefines `EmptyState` locally instead of `components/ui/EmptyState`; multiple inline modal copies in `app/projects/page.tsx`.
- Root cause: refactor leftovers.
- Fix: delete Shell.tsx, use shared EmptyState/Dialog.

### UI-015 — Markdown code theme not theme-aware (P2)
- Evidence: `components/chat/MarkdownContent.tsx:4` imports `highlight.js/styles/github-dark.css`; pre bg `#0b0d12` fixed. Light mode still shows dark code blocks.
- Root cause: fixed dark code theme.
- Fix: either keep as intentional "dark code" with label, or load github.css in light and github-dark in dark based on resolved theme.

### UI-016 — `*` universal transition may cause perf/jank (P3)
- Evidence: `globals.css:24-28` `* { transition-property: color, background-color, border-color, box-shadow, opacity, transform; transition-duration: 150ms; }`. Reduced-motion override present (good).
- Root cause: global transition on every element.
- Fix: scope transitions to interactive components instead of `*`.

### UI-017 — ErrorBanner/Dialog use `alert`/`window.confirm` (P3)
- Evidence: `app/admin/page.tsx` uses `alert`/`window.confirm`; `app/projects/page.tsx` uses `window.confirm`; `components/ui/ErrorBanner.tsx` dismiss button renders mojibake-ish `×` (U+00D7) but acceptable.
- Root cause: native dialogs.
- Fix: use `Dialog` component for confirmations.

### UI-018 — Focus ring relies on global outline; some controls disable it (P2)
- Evidence: `components/ui/Input.tsx`, `Select.tsx` use `focus:outline-none` + `focus:ring-2` (good). `components/chat/PromptBar.tsx` textarea `outline-none` without focus-visible ring (only global outline, which may be suppressed by reset? global `:focus-visible` still applies 2px accent). Actually okay. But `components/efficiency/*` custom buttons lack focus-visible rings.
- Root cause: inconsistent focus styles.
- Fix: ensure all interactive elements retain `focus-visible:ring-2`.

## Top-10 polish list (ordered by user impact)

1. Fix primary button text contrast in dark mode (UI-001) + accent text color (UI-002).
2. Migrate hardcoded gray-*/indigo/etc. to tokens (UI-004) so light mode works.
3. Remove light-only glow / make code blocks theme-aware (UI-005, UI-015).
4. Add focus management to Dialog + refactor projects modals (UI-007).
5. Associate form labels (UI-008) for screen readers.
6. Make mobile sidebar responsive with drawer (UI-013).
7. Add aria-labels + ARIA tabs (UI-009, UI-010).
8. Fix accent-subtle contrast (UI-003).
9. Enforce radius scale (UI-011) and touch targets (UI-012).
10. Clean dead code + replace native confirm/alert with Dialog (UI-014, UI-017).

## Notes
- Tokens match approved spec; no changes needed there.
- Reduced-motion handling in `globals.css` is correct.
- Icon usage is lucide-react only (no emoji, no leftover inline SVG except Spinner and dashboard charts).
- `next.config.mjs`/build not re-run for this audit.