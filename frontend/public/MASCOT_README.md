# Skept mascot drop-in

Drop the approved transparent PNG at:

`frontend/public/skept-owl.png`

Specs:
- Transparent background
- Front view
- At least 512px on the longest side
- Optimized, under 500KB

The shared `Mascot` component loads `/skept-owl.png` first and falls back to `/skept-owl.svg` if the PNG is missing or fails to load. Every `Mascot` usage upgrades automatically once the PNG is dropped in — no code changes required.

The favicon stays SVG by design (`frontend/app/icon.svg`).
