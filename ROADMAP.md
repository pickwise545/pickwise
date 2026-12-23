# PickWise 3-Site Network Master Blueprint

## 1. Current Status: PickWise — Home (Live & Automated)
- **Live Site:** https://pickwise545.github.io/pickwise/ (10 guides live with real manufacturer studio photos & inline W × D × H schematics)
- **GitHub Repo:** https://github.com/pickwise545/pickwise
- **TikTok Account:** @pickwise545 (Connected to Buffer as `pick.wise3`, ID `6b1c56585ead0a865d9bc3b7`)
- **Automated Pipeline (**`auto-guide.yml`**):**
  - Runs automatically every **Monday, Wednesday, & Friday**
  - Uses `GEMINI_API_KEY` (`gemini-3.5-flash-lite`) to pop topics from `data/topic-queue.txt` (and invent new topics once empty)
  - Pulls brand-agnostic official manufacturer photos via `agents/fetch_product_assets.py`
  - Builds 1080×1920 safe-zone TikTok slides via `agents/build_tiktok_slides.py`
  - Deploys website updates to GitHub Pages and queues carousels in Buffer via `agents/push_to_buffer.py`
- **Alerts & Admin Email:** `pickwise545@gmail.com` (verified on GitHub for workflow failure alerts)

## 2. Next Human Checkpoints for PickWise — Home
1. **Late Next Week (Around Dec 17–18, 2026 — Once 11–12 Guides Are Live):**
   - Add `https://pickwise545.github.io/pickwise/` to the `@pickwise545` TikTok bio.
   - Apply to **Walmart Affiliates** (`https://affiliates.walmart.com/` via Impact.com).
   - Apply to **Walmart Creator** (`https://creator.walmart.com/`).
2. **After Walmart Approval:**
   - Complete W-9 and ACH direct deposit setup in Impact.com within 48 hours.
   - Swap plain `walmart.com` URLs in `data/*.json` for tracked Impact affiliate links and uncomment `#ad` / `#WalmartPartner` disclosures in `agents/build_tiktok_slides.py`.

## 3. Shared Infrastructure for Sites #2 & #3
- **GitHub (**`pickwise545`**):** Host all 3 repos under the same `pickwise545` account, reusing `GEMINI_API_KEY` and `BUFFER_API_KEY` secrets.
- **Buffer (Single Free Account — 3 Channels):** Use the existing free Buffer account (supports up to 3 channels) across all 3 PickWise brands.
- **Affiliate Networks:** Register Sites #2 and #3 as additional website properties inside your existing **Impact.com**, **CJ Affiliate**, and **FlexOffers** accounts (no separate tax/bank setup needed).
- **Social Channels:** TikTok + Instagram + **Facebook Pages** (Facebook performs especially well for Vehicle/Marine and Insurance audiences and allows clickable links directly in post captions; Meta Business Suite can auto-mirror Instagram posts to Facebook Pages for free).

## 4. Planned Expansion Repos (Roll Out After Site #1 Approval)

### Site #2: PickWise — Vehicle & Marine
- **Target Repo / URL:** `pickwise545/pickwise-motors` → `https://pickwise545.github.io/pickwise-motors/`
- **Content Focus:** Spec-checked comparisons for cars, motorcycles/trikes, and boats/PWCs (dry weight, seat height, beam width, draft, towing capacity) + fitment/maintenance accessories.
- **Photo Sources:** Official OEM press/media galleries (Can-Am/BRP, Polaris, Yamaha, Ford, Toyota, Sea-Doo, Boston Whaler).
- **Monetization:** Dealer quote lead-gen programs (Impact, CJ Affiliate, FlexOffers) + aftermarket gear (RevZilla, Walmart, Amazon).

### Site #3: PickWise — Insurance Guide
- **Target Repo / URL:** `pickwise545/pickwise-insure` → `https://pickwise545.github.io/pickwise-insure/`
- **Content Focus:** Coverage & cost comparisons for auto, motorcycle/trike, boat/watercraft, and home insurance (strictly avoiding carrier brand names in domain URLs).
- **Monetization:** Pay-per-quote CPL affiliate programs ($8–$20+ per completed quote) via CJ Affiliate, FlexOffers, and quote exchanges (Liberty Mutual, Progressive, GEICO, NetQuote/EverQuote).
