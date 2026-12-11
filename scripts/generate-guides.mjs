import { readdirSync, readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { escapeHtml, pageShell, tierLabel } from './layout.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const dataDir = resolve(root, 'data')
const guidesDir = resolve(root, 'guides')

mkdirSync(guidesDir, { recursive: true })

/** Normalize JSON asset paths to root-relative (no leading slash) for GitHub Pages base. */
function assetPath(value) {
  return String(value || '').replace(/^\//, '')
}

function loadGuides() {
  return readdirSync(dataDir)
    .filter((f) => f.endsWith('.json'))
    .map((f) => JSON.parse(readFileSync(resolve(dataDir, f), 'utf8')))
    .sort((a, b) => a.title.localeCompare(b.title))
}

function productCard(product) {
  const dims = product.dimensions
  const retailers = (product.retailers || [])
    .map(
      (r) =>
        `<a class="button button-secondary" href="${escapeHtml(r.url)}" target="_blank" rel="${escapeHtml(r.rel || 'sponsored noopener')}">${escapeHtml(r.name)}</a>`,
    )
    .join('\n            ')

  return `<article class="product-card">
        <div class="product-media">
          <img src="../${escapeHtml(assetPath(product.image))}" alt="" width="400" height="300" />
        </div>
        <div>
          <span class="tier tier-${escapeHtml(product.price_tier)}">${tierLabel(product.price_tier)}</span>
          <h3>${escapeHtml(product.brand)} ${escapeHtml(product.name)}</h3>
          <p class="brand-line">${escapeHtml(product.best_for)}</p>
          <div class="dims" aria-label="Dimensions">
            <span class="dim-chip">${dims.width_in}" W</span>
            <span class="dim-chip">${dims.depth_in}" D</span>
            <span class="dim-chip">${dims.height_in}" H</span>
          </div>
          <p class="brand-line">${escapeHtml(dims.notes || '')}</p>
          <h4>Specs</h4>
          <ul class="spec-list">
            ${(product.specs || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('\n            ')}
          </ul>
          <div class="pro-con">
            <div>
              <h4>Pros</h4>
              <ul class="spec-list">
                ${(product.pros || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('\n                ')}
              </ul>
            </div>
            <div>
              <h4>Cons</h4>
              <ul class="spec-list">
                ${(product.cons || []).map((s) => `<li>${escapeHtml(s)}</li>`).join('\n                ')}
              </ul>
            </div>
          </div>
          <div class="retailer-links">
            ${retailers}
          </div>
        </div>
      </article>`
}

function compareTable(guide) {
  const rows = guide.products
    .map((p) => {
      const d = p.dimensions
      return `<tr>
            <td>${escapeHtml(p.brand)}<br /><strong>${escapeHtml(p.name)}</strong></td>
            <td><span class="tier tier-${escapeHtml(p.price_tier)}">${tierLabel(p.price_tier)}</span></td>
            <td>${d.width_in}" × ${d.depth_in}" × ${d.height_in}"</td>
            <td>${escapeHtml(p.best_for)}</td>
          </tr>`
    })
    .join('\n          ')

  return `<div class="compare-wrap">
        <table class="compare-table">
          <thead>
            <tr>
              <th>Product</th>
              <th>Tier</th>
              <th>Footprint (W×D×H)</th>
              <th>Best for</th>
            </tr>
          </thead>
          <tbody>
          ${rows}
          </tbody>
        </table>
      </div>`
}

function guidePage(guide) {
  const body = `
      <div class="container guide-hero">
        <p class="kicker">${escapeHtml(guide.hero_kicker || guide.category)}</p>
        <h1>${escapeHtml(guide.title)}</h1>
        <p class="lede">${escapeHtml(guide.subtitle)}</p>
        <p class="meta-row"><span>Updated ${escapeHtml(guide.updated)}</span><span>${guide.products.length} products</span></p>
      </div>
      <div class="container section">
        <p class="disclosure-banner">PickWise may earn a commission from qualifying retailer links. Prices are shown only as Budget / Mid / Premium tiers — we do not list dollar amounts. <a href="../affiliate-disclosure.html">Affiliate disclosure</a>.</p>
        <div class="prose">
          <p>${escapeHtml(guide.intro)}</p>
          ${guide.fit_notes ? `<p><strong>Fit note:</strong> ${escapeHtml(guide.fit_notes)}</p>` : ''}
        </div>
        <h2>Quick comparison</h2>
        ${compareTable(guide)}
        <h2>Product notes</h2>
        <div class="product-stack">
          ${guide.products.map(productCard).join('\n          ')}
        </div>
        <section class="verdict-box">
          <h2>Editorial verdict</h2>
          <p>${escapeHtml(guide.verdict)}</p>
        </section>
        <div class="prose">
          <h2>How we compared</h2>
          <p>${escapeHtml(guide.methodology)}</p>
        </div>
      </div>`

  return pageShell({
    title: `${guide.title} · PickWise`,
    description: guide.subtitle,
    pathPrefix: '../',
    active: 'guides',
    body,
  })
}

function guidesIndex(guides) {
  const cards = guides
    .map(
      (g) => `<a class="guide-card" href="./${escapeHtml(g.slug)}.html">
          <img src="../${escapeHtml(assetPath(g.catalog_image))}" alt="" width="480" height="360" />
          <p class="kicker">${escapeHtml(g.category)}</p>
          <h3>${escapeHtml(g.title)}</h3>
          <p>${escapeHtml(g.catalog_blurb || g.subtitle)}</p>
          <p class="meta-row"><span>${g.products.length} products</span><span>Updated ${escapeHtml(g.updated)}</span></p>
        </a>`,
    )
    .join('\n        ')

  const body = `
      <div class="container page-hero">
        <p class="kicker">Buying guides</p>
        <h1>Kitchen & pantry comparisons</h1>
        <p class="lede">National-brand organizers measured by fit — dimensions, clearances, and price tiers. No cart. No checkout.</p>
      </div>
      <div class="container section">
        <div class="guide-grid">
        ${cards}
        </div>
      </div>`

  return pageShell({
    title: 'Guides · PickWise',
    description: 'Editorial buying guides for small-space kitchen and pantry organization.',
    pathPrefix: '../',
    active: 'guides',
    body,
  })
}

function homePage(guides) {
  const cards = guides
    .map(
      (g) => `<a class="guide-card" href="guides/${escapeHtml(g.slug)}.html">
          <img src="${escapeHtml(assetPath(g.catalog_image))}" alt="" width="480" height="360" />
          <p class="kicker">${escapeHtml(g.category)}</p>
          <h3>${escapeHtml(g.title)}</h3>
          <p>${escapeHtml(g.catalog_blurb || g.subtitle)}</p>
        </a>`,
    )
    .join('\n        ')

  const body = `
      <section class="hero-bleed" aria-label="PickWise">
        <div class="hero-visual" aria-hidden="true">
          <img src="images/placeholders/hero-kitchen.svg" alt="" width="1600" height="1000" />
        </div>
        <div class="container hero">
          <p class="hero-brand">PickWise</p>
          <h1>Buy for the cabinet you have — not the one in the ad.</h1>
          <p class="lede">Exact dimensions and Budget / Mid / Premium tiers for small-space kitchens. No cart.</p>
          <div class="cta-row">
            <a class="button button-primary" href="guides/index.html">Browse guides</a>
            <a class="button button-secondary" href="about.html">How we review</a>
          </div>
        </div>
      </section>
      <section class="container section" id="catalog">
        <div class="section-head">
          <h2>Current guides</h2>
          <p>Three complete comparisons covering under-sink pull-outs, pantry canisters, and expandable drawer organizers.</p>
        </div>
        <div class="guide-grid">
        ${cards}
        </div>
      </section>`

  return pageShell({
    title: 'PickWise — Small-space kitchen buying guides',
    description:
      'PickWise publishes editorial product comparisons for under-sink organizers, pantry canisters, and drawer dividers.',
    pathPrefix: '',
    active: 'home',
    body,
  })
}

const guides = loadGuides()

writeFileSync(resolve(root, 'index.html'), homePage(guides))
writeFileSync(resolve(guidesDir, 'index.html'), guidesIndex(guides))

for (const guide of guides) {
  writeFileSync(resolve(guidesDir, `${guide.slug}.html`), guidePage(guide))
}

console.log(`Generated home + guides index + ${guides.length} guide pages.`)
