# PickWise

Editorial buying guides for small-space kitchen and pantry organization.  
GitHub / social handle: **@pickwise545**

PickWise is a static affiliate comparison site — **no shopping cart, no checkout, no dollar prices**. Products use Budget / Mid / Premium tiers. Content lives in structured JSON under `data/`.

## Quick start

```bash
npm install
npm run dev
```

Dev server: `http://127.0.0.1:4317`

```bash
npm run build   # generates guide HTML, then builds dist/ for GitHub Pages
npm run preview
```

## Content

| File | Guide |
|------|--------|
| `data/under-sink-organizers.json` | Under-sink pull-outs around pipes |
| `data/pantry-canister-sets.json` | Airtight canisters by footprint & stack height |
| `data/drawer-dividers.json` | Expandable organizers for shallow vs deep drawers |

`npm run generate` (also runs before `dev` / `build`) turns those files into `guides/*.html` and refreshes the homepage catalog.

## TikTok carousel exporter

Requires Python 3 and Pillow:

```bash
pip install -r requirements.txt
python agents/build_tiktok_slides.py data/under-sink-organizers.json
```

Output lands in `output/tiktok/<slug>/`:

- `01-cover.png`
- product slides (`02-….png` …)
- `NN-verdict.png`
- `caption.txt` (hashtags included; affiliate disclosure tags omitted until approved)

Pre-generated slides for all three sample guides are committed under `output/tiktok/`.

## Site pages

- `index.html` — brand hero + catalog  
- `guides/` — index + per-guide comparisons  
- `about.html`, `contact.html`, `privacy.html`, `affiliate-disclosure.html`  
- `public/images/pickwise-avatar.png` — 500×500 social avatar  

## GitHub Pages

Push to `main` runs `.github/workflows/pages.yml`, which builds `dist/` and deploys to GitHub Pages. The workflow sets `VITE_BASE=/pickwise/` so project Pages land at `https://<user>.github.io/pickwise/`. Local/dev defaults to `/`. Enable Pages in the repository settings (Source: GitHub Actions).

## Editorial rules

See `.cursor/rules/editorial-affiliate.mdc` — measured tone, price tiers only, no scraped retailer images, disclose affiliates on site pages.
