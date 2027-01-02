# PickWise

Spec-checked buying guides for everyday gear — home, tech, garage, auto, pet, outdoor, and kitchen.  
GitHub / social handle: **@pickwise545**

PickWise is a static affiliate comparison site — **no shopping cart, no checkout, no dollar prices**. Products use Budget / Mid / Premium tiers with exact dimensions or capacity/fit specs. Content lives in structured JSON under `data/`.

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

Guides live in `data/*.json`. Each guide keeps its catalog kicker in `category` and a top-level browse label in `section` (`Kitchen`, `Garage`, `Car`, `Office`, `Storage`, and other rooms when a guide needs them).  
`npm run generate` (also runs before `dev` / `build`) turns those files into `guides/*.html`, writes one section page per populated `section` (for example `guides/kitchen.html`), and refreshes the homepage as a category directory. Empty sections stay hidden until a guide needs them. A category page keeps a simple guide list while its current guides are still one product type. When current guides are different types, the generator writes a subcategory page for each populated type and does not create empty subcategory pages for future products. The publisher puts a new guide on the matching subcategory page, or creates that subcategory page when the guide does not fit. Generated guide pages keep Amazon buttons (including `tag=pickwise545-20`) and brand-site buttons, and they omit Walmart and Target until those stores approve PickWise.

## Autonomous publishing queue

Topic ideas live in `data/topic-queue.txt` (one title per line).  
`npm run publish-next` (or `python3 agents/auto_publish_next.py`) pops the top topic, writes/refreshes `data/<slug>.json`, fetches manufacturer photos, and builds TikTok slides. When the queue is empty, the publisher invents a diverse everyday-gear topic via Gemini (or Venice/OpenAI fallback).

```bash
pip install -r requirements.txt
npm run publish-next           # process 1 topic
python3 agents/auto_publish_next.py --count 4
```

LLM order for brand-new topics: `GEMINI_API_KEY` (`gemini-3.5-flash-lite` by default) → optional Venice (`VENICE_API_KEY`, else `PICKWISE545_API_KEY`, else `PICKWISE_API_KEY`) → optional OpenAI (`OPENAI_API_KEY`, else `OPENAI_API`). Standard names win when both a standard name and an alias are set. Existing guides and the seeded blueprints still publish without a key. Scheduled auto-publish also deploys GitHub Pages after the new guide is committed.  
GitHub Actions workflow `.github/workflows/auto-guide.yml` runs on `workflow_dispatch` and a Mon/Wed/Fri cron — add `GEMINI_API_KEY` (and optional Venice/OpenAI keys or the aliases above) as repository secrets so scheduled runs can generate unseen topics.

### Buffer TikTok queue

After slides are built, `agents/push_to_buffer.py` uploads the carousel to Buffer’s GraphQL API (`createPost`, `mode: addToQueue`). Set `BUFFER_API_KEY` (required). `BUFFER_TIKTOK_CHANNEL_ID` is optional — when missing, malformed, or set to an organization id, the script resolves the real 24-character TikTok `channelId` from `account { organizations { channels { id service name } } }`. Optional `BUFFER_ORGANIZATION_ID`. Missing `BUFFER_API_KEY` skips cleanly.

```bash
npm run buffer -- --slug fridge-freezer-bins
```

`npm run build` copies `output/tiktok/` → `dist/tiktok/` so GitHub Pages serves slides at `https://pickwise545.github.io/pickwise/tiktok/<slug>/<file>.png` for Buffer’s upload-from-URL path.

### AI demo videos (Mon–Fri TikTok path)

Agent-led short vertical demos (1080×1920 MP4) use the **local manufacturer still** as the reference frame — never retailer CDNs. Remotion composition animates captions, zoom/pan, **W × D × H** callouts, and **Budget / Mid / Premium** badges (no dollar amounts).

1. **Generate (default = lifestyle I2V + Remotion overlays)** — Agnes Image 2.5 Flash composites the manufacturer still into a 9:16 in-room scene, then Agnes Video 2.5 Flash animates **2× ~9s clips** (65s gap, busy-queue long-task retries, optional portrait-rotation fix). Remotion adds W×D×H / Budget·Mid·Premium badges + AI disclosure; `edge-tts` adds voiceover. Fallback: HF Wan/LTX if Agnes is unavailable. Needs Node 22+, `ffmpeg`, Pillow, `gradio_client`, `edge-tts`.

```bash
# apt install ffmpeg   # once, locally
pip install -r requirements.txt
npm run demo-remotion:install   # once (or when remotion/package.json changes)
npm run demo-video -- --slug fridge-freezer-bins --product "OXO Good Grips Fridge Organization Bin"
# → output/tiktok-demos/<slug>/demo.mp4 + caption.txt (+ lifestyle-meta.json)

# Still-only Remotion / ffmpeg fallbacks:
npm run demo-video -- --slug fridge-freezer-bins --product "OXO…" --backend remotion
npm run demo-video -- --slug fridge-freezer-bins --product "OXO…" --backend ffmpeg
```

**Agnes key (preferred free I2V):** create at https://agnes-ai.com developer console → add GitHub secret `AGNES_API_KEY`. Without it, the lifestyle path falls back to public HF Spaces (optional `HF_TOKEN` for higher ZeroGPU quota).

2. **Review first — never auto-queue.** Demos are for Richard’s eyes before Buffer. There is **no Mon–Fri schedule** that posts demos.

3. **Queue to Buffer TikTok only after explicit approval** (`--approve` required; tus video upload + `createPost`):

```bash
npm run demo-buffer -- --slug fridge-freezer-bins --approve
```

GitHub: workflow **Buffer queue demo (approval required)** — type exactly `APPROVE` in the confirm field (only after Richard says so). Render-only workflow: **AI demo video (review only)** — never touches Buffer.

On-screen + caption disclaimer: *AI-generated visualization — not real footage of this product.* Captions use PickWise hashtags and omit `#ad` until affiliate approval. No dollar prices.

**Remotion license** ([FAQ](https://www.remotion.dev/docs/license/faq), [terms](https://www.remotion.dev/docs/terms)): free for individuals and teams/orgs of up to 3 people (commercial use allowed), and for qualifying non-profits. Organizations with **4+ people** need a [Company License](https://www.remotion.dev/pricing). PickWise is currently a solo/small-team project and fits the Free License; if headcount grows past 3, buy a Company License before continued use. No Remotion account or secret is required for Free License rendering.

**Secrets**

| Secret | Required? | Purpose |
|--------|-----------|---------|
| `AGNES_API_KEY` | preferred for lifestyle I2V | Agnes Video 2.5 Flash (free promo) |
| `HF_TOKEN` | optional fallback | Higher ZeroGPU quota on HF Spaces |
| `BUFFER_API_KEY` | for Buffer queue (after approval) | Queue the MP4 to TikTok |
| `BUFFER_TIKTOK_CHANNEL_ID` | optional | Auto-resolved when missing |
| `REPLICATE_API_TOKEN` | only if `--backend replicate` | Paid image→video (avoid) |

Workflows: `.github/workflows/demo-video.yml` (render/review only) and `.github/workflows/demo-buffer.yml` (manual APPROVE → Buffer). Never auto-posts.

## Manufacturer product photos

Each product may include optional `manufacturer_url` (official brand `.com` product page — never Walmart/Amazon). `agents/fetch_product_assets.py` is brand-agnostic: it opens that page (or resolves one), then pulls studio images from JSON-LD / Open Graph / product galleries.

Products store a relative `image` path (for example `images/products/<slug>.jpg`). Empty strings mean “not yet sourced.” The fetcher pulls clean studio shots from official manufacturer sites only — never Walmart or Amazon CDNs — validates size (≥400×400, rejects logos/placeholders), writes files under `public/images/products/`, and updates `data/*.json`.

```bash
pip install -r requirements.txt
npm run fetch-images
# or: python3 agents/fetch_product_assets.py
# python3 agents/fetch_product_assets.py --force   # re-download everything
```

## TikTok carousel exporter

Requires Python 3 and Pillow (`pip install -r requirements.txt`):

```bash
npm run tiktok
# or: python3 agents/build_tiktok_slides.py data/under-sink-organizers.json
```

Output lands in `output/tiktok/<slug>/`:

- `01-cover.png`
- product slides (`02-….png` …)
- `NN-verdict.png`
- `caption.txt` (hashtags included; affiliate disclosure tags omitted until approved)

Pre-generated slides are committed under `output/tiktok/`.

## Site pages

- `index.html` — brand hero + category menu  
- `guides/` — index, section pages, populated subcategory pages, and per-guide comparisons  
- `about.html`, `contact.html`, `privacy.html`, `affiliate-disclosure.html`  
- `public/images/pickwise-avatar.png` — 500×500 social avatar  

## GitHub Pages

Push to `main` runs `.github/workflows/pages.yml`, which builds `dist/` and deploys to GitHub Pages. Auto-publish also dispatches that workflow after committing a new guide, because a `GITHUB_TOKEN` push does not start Pages on its own. The workflow sets `VITE_BASE=/pickwise/` so project Pages land at `https://<user>.github.io/pickwise/`. Local/dev defaults to `/`. Enable Pages in the repository settings (Source: GitHub Actions).

## Analytics

Page visits and outbound retailer clicks (Amazon, Walmart, Target, and other buttons) go to GoatCounter. Site code: `pickwise545`. Daily dashboard: https://pickwise545.goatcounter.com/ — sign in, then set the date range to today. Page paths are visits; rows named `outbound-amazon`, `outbound-walmart`, `outbound-target`, and `outbound-<host>` are button clicks.

Tracking starts after this code is on `main` and GitHub Pages deploys. Local `localhost` / `127.0.0.1` traffic is ignored. GoatCounter does not use cookies.

## Editorial rules

See `.cursor/rules/editorial-affiliate.mdc` — measured tone, price tiers only, no scraped retailer images, disclose affiliates on site pages.
