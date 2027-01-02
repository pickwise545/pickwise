import { readdirSync, readFileSync, writeFileSync, mkdirSync, existsSync, unlinkSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { escapeHtml, pageShell, tierLabel } from './layout.mjs'
import { checkProductPhotos } from './check-product-photos.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const dataDir = resolve(root, 'data')
const guidesDir = resolve(root, 'guides')
const publicDir = resolve(root, 'public')

mkdirSync(guidesDir, { recursive: true })

/** Normalize JSON asset paths to root-relative (no leading slash) for GitHub Pages base. */
function assetPath(value) {
  return String(value || '').replace(/^\//, '')
}

function loadGuides() {
  return readdirSync(dataDir)
    .filter(
      (f) =>
        f.endsWith('.json') &&
        f !== 'verified-product-photos.json' &&
        f !== 'subcategories.json',
    )
    .map((f) => JSON.parse(readFileSync(resolve(dataDir, f), 'utf8')))
    .filter((g) => g && g.slug && Array.isArray(g.products))
    .sort((a, b) => a.title.localeCompare(b.title))
}

function productLabel(product) {
  const brand = String(product.brand || '').trim()
  const name = String(product.name || '').trim()
  if (brand && name.toLowerCase().startsWith(`${brand.toLowerCase()} `)) return name
  return `${brand} ${name}`.trim()
}

/** True when a product image path points at a real file under public/. */
function localProductPhotoExists(imagePath) {
  const rel = assetPath(imagePath).trim()
  if (!rel || rel.startsWith('images/placeholders/')) return false
  return existsSync(resolve(publicDir, rel))
}

/**
 * Prefer a Mid-tier product photo, then Premium ("top pick" weight), then any
 * product with a local studio image. Fall back to the category SVG placeholder.
 */
function guideCardThumb(guide) {
  const products = Array.isArray(guide.products) ? guide.products : []
  const withPhoto = products.filter((p) => localProductPhotoExists(p.image))
  const pick =
    withPhoto.find((p) => p.price_tier === 'mid') ||
    withPhoto.find((p) => p.price_tier === 'premium') ||
    withPhoto[0] ||
    null

  if (pick) {
    const src = assetPath(pick.image)
    const alt = productLabel(pick)
    return {
      src,
      alt,
      isPhoto: true,
    }
  }

  return {
    src: assetPath(guide.catalog_image || 'images/placeholders/under-sink.svg'),
    alt: '',
    isPhoto: false,
  }
}

function guideCardImageHtml(guide, { pathPrefix = '' } = {}) {
  const thumb = guideCardThumb(guide)
  const src = `${pathPrefix}${thumb.src}`
  const cls = thumb.isPhoto ? 'guide-card-thumb is-photo' : 'guide-card-thumb is-placeholder'
  return `<div class="${cls}"><img src="${escapeHtml(src)}" alt="${escapeHtml(thumb.alt)}" width="480" height="360" loading="lazy" /></div>`
}

/** Top-level browse labels. Empty groups stay hidden until a guide needs them. */
const SECTION_ORDER = [
  'Kitchen',
  'Garage',
  'Car',
  'Office',
  'Storage',
  'Bathroom',
  'Pet',
  'Outdoor',
  'Shed',
]

function guideSection(guide) {
  const section = String(guide.section || '').trim()
  if (!section) {
    throw new Error(`Guide ${guide.slug || guide.title || '(unknown)'} is missing top-level "section"`)
  }
  return section
}

function sectionAnchor(section) {
  return String(section)
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
}

function sectionPageFile(section) {
  const slug = sectionAnchor(section)
  if (!slug || slug === 'index') {
    throw new Error(`Section "${section}" cannot map to a guides page filename`)
  }
  return `${slug}.html`
}

const SECTION_BLURBS = {
  Kitchen: 'Pantry, drawer, cabinet, fridge, and sink organizers checked by footprint and fit.',
  Garage: 'Wall tracks and tool storage checked by stud spacing, rail length, and load.',
  Car: 'Roadside kits checked by peak amps, hose reach, and packed size.',
  Office: 'Desk accessories checked by clamp range, tray depth, and cable clearance.',
  Storage: 'Mobile and gap storage checked by width, wheel clearance, and shelf height.',
  Bathroom: 'Bath storage checked by gap width, height, and moisture fit.',
  Pet: 'Carriers and pet gear checked by published size limits.',
  Outdoor: 'Patio and outdoor gear checked by cover dimensions and weather fit.',
  Shed: 'Shed storage checked by wall space, hook range, and clearance.',
}

function sectionBlurb(section) {
  return SECTION_BLURBS[section] || 'Spec-checked comparisons for this category, measured by published fit and capacity.'
}

const SUBCATEGORY_CATALOG = JSON.parse(
  readFileSync(resolve(dataDir, 'subcategories.json'), 'utf8'),
)

function guideSubcategory(guide) {
  return String(guide.subcategory || '').trim()
}

function subcategoryCatalogEntry(section, name) {
  const entries = Array.isArray(SUBCATEGORY_CATALOG[section]) ? SUBCATEGORY_CATALOG[section] : []
  const wanted = String(name || '').trim().toLowerCase()
  return entries.find((entry) => String(entry.name || '').trim().toLowerCase() === wanted) || null
}

function subcategoryBlurb(section, name) {
  const entry = subcategoryCatalogEntry(section, name)
  if (entry?.blurb) return entry.blurb
  return `Spec-checked ${name} comparisons in ${section}, measured by published fit and capacity.`
}

function subcategoryPageFile(section, subcategory) {
  const sectionSlug = sectionAnchor(section)
  const subSlug = sectionAnchor(subcategory)
  if (!sectionSlug || !subSlug || subSlug === 'index') {
    throw new Error(`Subcategory "${subcategory}" in ${section} cannot map to a guides page filename`)
  }
  return `${sectionSlug}-${subSlug}.html`
}

/** Split a category only when current guides already use two or more populated subcategories. */
function sectionUsesSubcategories(items) {
  const names = new Set(items.map(guideSubcategory).filter(Boolean))
  if (names.size < 2) return false
  if (items.some((guide) => !guideSubcategory(guide))) {
    throw new Error(
      `Section has mixed subcategory data: every guide needs "subcategory" once product types split`,
    )
  }
  return true
}

function groupedSubcategories(section, items) {
  const groups = new Map()
  for (const guide of items) {
    const name = guideSubcategory(guide)
    if (!name) {
      throw new Error(
        `Guide ${guide.slug} is in split section ${section} but is missing "subcategory"`,
      )
    }
    if (!groups.has(name)) groups.set(name, [])
    groups.get(name).push(guide)
  }

  const catalogNames = (SUBCATEGORY_CATALOG[section] || []).map((entry) => entry.name)
  const ordered = []
  for (const name of catalogNames) {
    if (groups.has(name)) {
      ordered.push([name, groups.get(name)])
      groups.delete(name)
    }
  }
  for (const [name, guides] of groups) {
    ordered.push([name, guides])
  }
  return ordered
}

function groupedGuides(guides) {
  const groups = new Map()
  for (const guide of guides) {
    const section = guideSection(guide)
    if (!groups.has(section)) groups.set(section, [])
    groups.get(section).push(guide)
  }

  const ordered = []
  for (const section of SECTION_ORDER) {
    if (groups.has(section)) {
      ordered.push([section, groups.get(section)])
      groups.delete(section)
    }
  }
  for (const [section, items] of groups) {
    ordered.push([section, items])
  }
  return ordered
}

function categoryCountLabel(count) {
  return count === 1 ? '1 guide' : `${count} guides`
}

function categoryDirectoryHtml(groups, { hrefFor }) {
  const items = groups
    .map(([section, guides]) => {
      const href = hrefFor(section)
      return `<a class="category-menu-item" href="${escapeHtml(href)}">
            <span class="category-menu-name">${escapeHtml(section)}</span>
            <span class="category-menu-count">${escapeHtml(categoryCountLabel(guides.length))}</span>
            <span class="category-menu-blurb">${escapeHtml(sectionBlurb(section))}</span>
          </a>`
    })
    .join('\n          ')

  return `<nav class="category-menu" aria-label="Browse by category">
          ${items}
        </nav>`
}

function categoryNavHtml(groups, { hrefFor, currentSection = '' } = {}) {
  const links = groups
    .map(([section, items]) => {
      const current = section === currentSection ? ' aria-current="page"' : ''
      return `<a href="${escapeHtml(hrefFor(section))}"${current}>${escapeHtml(section)} <span>${escapeHtml(categoryCountLabel(items.length))}</span></a>`
    })
    .join('\n          ')
  return `<nav class="category-nav" aria-label="Browse by category">
          ${links}
        </nav>`
}

function guideCardHtml(guide, { href, pathPrefix = '', showMeta = false } = {}) {
  const meta = showMeta
    ? `<p class="meta-row"><span>${guide.products.length} products</span><span>Updated ${escapeHtml(guide.updated)}</span></p>`
    : ''
  return `<a class="guide-card" href="${escapeHtml(href)}">
          ${guideCardImageHtml(guide, { pathPrefix })}
          <p class="kicker">${escapeHtml(guide.category)}</p>
          <h3>${escapeHtml(guide.title)}</h3>
          <p>${escapeHtml(guide.catalog_blurb || guide.subtitle)}</p>
          ${meta}
        </a>`
}

function subcategoryDirectoryHtml(section, subGroups) {
  const items = subGroups
    .map(([name, guides]) => {
      const href = `./${subcategoryPageFile(section, name)}`
      return `<a class="category-menu-item" href="${escapeHtml(href)}">
            <span class="category-menu-name">${escapeHtml(name)}</span>
            <span class="category-menu-count">${escapeHtml(categoryCountLabel(guides.length))}</span>
            <span class="category-menu-blurb">${escapeHtml(subcategoryBlurb(section, name))}</span>
          </a>`
    })
    .join('\n          ')

  return `<nav class="category-menu" aria-label="Browse ${escapeHtml(section)} by subcategory">
          ${items}
        </nav>`
}

function sectionPage(section, items, groups) {
  const split = sectionUsesSubcategories(items)
  const listing = split
    ? subcategoryDirectoryHtml(section, groupedSubcategories(section, items))
    : `<div class="guide-grid">
        ${items
          .map((guide) =>
            guideCardHtml(guide, {
              href: `./${guide.slug}.html`,
              pathPrefix: '../',
              showMeta: true,
            }),
          )
          .join('\n        ')}
        </div>`
  const lede = split
    ? `${sectionBlurb(section)} Choose a subcategory. ${categoryCountLabel(items.length)} in this section. No cart. No checkout.`
    : `${sectionBlurb(section)} ${categoryCountLabel(items.length)} in this section. No cart. No checkout.`

  const body = `
      <div class="container page-hero">
        <p class="kicker"><a href="./index.html">Guides</a></p>
        <h1>${escapeHtml(section)}</h1>
        <p class="lede">${escapeHtml(lede)}</p>
      </div>
      <div class="container section">
        ${categoryNavHtml(groups, {
          hrefFor: (name) => `./${sectionPageFile(name)}`,
          currentSection: section,
        })}
        ${listing}
      </div>`

  return pageShell({
    title: `${section} guides · PickWise`,
    description: `${section} buying guides from PickWise — ${sectionBlurb(section)}`,
    pathPrefix: '../',
    active: 'guides',
    body,
  })
}

function subcategoryPage(section, subcategory, items, groups) {
  const cards = items
    .map((guide) =>
      guideCardHtml(guide, {
        href: `./${guide.slug}.html`,
        pathPrefix: '../',
        showMeta: true,
      }),
    )
    .join('\n        ')

  const body = `
      <div class="container page-hero">
        <p class="kicker"><a href="./index.html">Guides</a> · <a href="./${escapeHtml(sectionPageFile(section))}">${escapeHtml(section)}</a></p>
        <h1>${escapeHtml(subcategory)}</h1>
        <p class="lede">${escapeHtml(subcategoryBlurb(section, subcategory))} ${escapeHtml(categoryCountLabel(items.length))} in this subcategory. No cart. No checkout.</p>
      </div>
      <div class="container section">
        ${categoryNavHtml(groups, {
          hrefFor: (name) => `./${sectionPageFile(name)}`,
          currentSection: section,
        })}
        <div class="guide-grid">
        ${cards}
        </div>
      </div>`

  return pageShell({
    title: `${subcategory} · ${section} guides · PickWise`,
    description: `${subcategory} buying guides from PickWise — ${subcategoryBlurb(section, subcategory)}`,
    pathPrefix: '../',
    active: 'guides',
    body,
  })
}

function reservedBrowseFiles(guides, groups) {
  const reserved = new Set(['index.html'])
  for (const guide of guides) reserved.add(`${guide.slug}.html`)
  for (const [section, items] of groups) {
    reserved.add(sectionPageFile(section))
    if (!sectionUsesSubcategories(items)) continue
    for (const [name] of groupedSubcategories(section, items)) {
      reserved.add(subcategoryPageFile(section, name))
    }
  }
  return reserved
}

function assertBrowsePagesDoNotCollide(guides, groups) {
  const guideSlugs = new Set(guides.map((g) => g.slug))
  const seen = new Map()
  const claim = (file, label) => {
    const slug = file.replace(/\.html$/, '')
    if (guideSlugs.has(slug)) {
      throw new Error(`${label} ${file} would overwrite guide ${slug}.html`)
    }
    if (seen.has(file)) {
      throw new Error(`${label} ${file} collides with ${seen.get(file)}`)
    }
    seen.set(file, label)
  }

  for (const [section, items] of groups) {
    claim(sectionPageFile(section), `Section page`)
    if (!sectionUsesSubcategories(items)) continue
    for (const [name] of groupedSubcategories(section, items)) {
      claim(subcategoryPageFile(section, name), `Subcategory page`)
    }
  }
}

function writeSectionPages(guides) {
  const groups = groupedGuides(guides)
  assertBrowsePagesDoNotCollide(guides, groups)
  const activeFiles = new Set(['index.html'])
  let subcategoryCount = 0

  for (const [section, items] of groups) {
    const file = sectionPageFile(section)
    activeFiles.add(file)
    writeFileSync(resolve(guidesDir, file), sectionPage(section, items, groups))

    if (!sectionUsesSubcategories(items)) continue
    for (const [name, subItems] of groupedSubcategories(section, items)) {
      const subFile = subcategoryPageFile(section, name)
      activeFiles.add(subFile)
      writeFileSync(resolve(guidesDir, subFile), subcategoryPage(section, name, subItems, groups))
      subcategoryCount += 1
    }
  }

  for (const section of SECTION_ORDER) {
    const file = sectionPageFile(section)
    if (!activeFiles.has(file)) {
      const path = resolve(guidesDir, file)
      if (existsSync(path)) unlinkSync(path)
    }
  }

  const reserved = reservedBrowseFiles(guides, groups)
  for (const file of readdirSync(guidesDir)) {
    if (!file.endsWith('.html')) continue
    if (reserved.has(file) || activeFiles.has(file)) continue
    unlinkSync(resolve(guidesDir, file))
  }

  return { groups, subcategoryCount }
}

function guidesIntroCopy(count) {
  if (count === 1) {
    return 'One complete comparison — exact dimensions, capacity, and Budget / Mid / Premium tiers before you buy.'
  }
  const numberWord =
    {
      2: 'Two',
      3: 'Three',
      4: 'Four',
      5: 'Five',
      6: 'Six',
      7: 'Seven',
      8: 'Eight',
      9: 'Nine',
      10: 'Ten',
      11: 'Eleven',
      12: 'Twelve',
    }[count] || String(count)
  return `${numberWord} complete comparisons across home, tech, garage, auto, pet, and everyday gear — measured by fit and specs, not marketing claims.`
}

/** Lightweight isometric-ish footprint schematic for W × D × H (no retailer photos). */
function dimensionDiagram(dims) {
  const w = Number(dims.width_in)
  const d = Number(dims.depth_in)
  const h = Number(dims.height_in)
  const maxSide = Math.max(w, d, h, 0.1)
  const boxW = Math.max(36, Math.round((w / maxSide) * 90))
  const boxD = Math.max(28, Math.round((d / maxSide) * 70))
  const boxH = Math.max(24, Math.round((h / maxSide) * 80))
  const ox = 28
  const oy = 118 - boxH
  const skew = Math.round(boxD * 0.45)

  return `<svg class="dim-diagram" viewBox="0 0 200 140" width="200" height="140" role="img" aria-label="Footprint ${w} by ${d} by ${h} inches">
            <rect x="0" y="0" width="200" height="140" rx="12" fill="#f7f4ef"/>
            <g fill="none" stroke="#5f7d5f" stroke-width="2">
              <path d="M${ox} ${oy + boxH} h${boxW} l${skew} ${-Math.round(boxD * 0.35)} h${-boxW} z" fill="rgba(122,154,122,0.18)"/>
              <path d="M${ox} ${oy} h${boxW} v${boxH} h${-boxW} z" fill="rgba(255,252,248,0.95)"/>
              <path d="M${ox + boxW} ${oy} l${skew} ${-Math.round(boxD * 0.35)} v${boxH} l${-skew} ${Math.round(boxD * 0.35)} z" fill="rgba(122,154,122,0.28)"/>
            </g>
            <text x="100" y="24" text-anchor="middle" fill="#2f3430" font-family="DM Sans, system-ui, sans-serif" font-size="11" font-weight="600">${w}" W × ${d}" D × ${h}" H</text>
            <text x="${ox + boxW / 2}" y="${oy + boxH + 16}" text-anchor="middle" fill="#4a524c" font-family="DM Sans, system-ui, sans-serif" font-size="10">W</text>
            <text x="${ox + boxW + skew / 2 + 10}" y="${oy + boxH / 2}" text-anchor="start" fill="#4a524c" font-family="DM Sans, system-ui, sans-serif" font-size="10">D</text>
            <text x="${ox - 10}" y="${oy + boxH / 2 + 4}" text-anchor="end" fill="#4a524c" font-family="DM Sans, system-ui, sans-serif" font-size="10">H</text>
          </svg>`
}

function productPhoto(product) {
  const src = assetPath(product.image || '').trim()
  if (!src) return ''
  const alt = productLabel(product)
  return `<img class="product-photo" src="../${escapeHtml(src)}" alt="${escapeHtml(alt)}" width="400" height="300" loading="lazy" />`
}

const UNAPPROVED_RETAILER_NAMES = new Set(['walmart', 'target'])
const UNAPPROVED_RETAILER_HOSTS = ['walmart.com', 'target.com']

function retailerHostname(url) {
  try {
    return new URL(String(url || '')).hostname.toLowerCase()
  } catch {
    return ''
  }
}

/** Omit Walmart and Target buttons until those stores approve PickWise. */
function isUnapprovedRetailer(retailer) {
  const name = String(retailer?.name || '')
    .trim()
    .toLowerCase()
  if (UNAPPROVED_RETAILER_NAMES.has(name)) return true
  const host = retailerHostname(retailer?.url)
  return UNAPPROVED_RETAILER_HOSTS.some((blocked) => host === blocked || host.endsWith(`.${blocked}`))
}

function visibleRetailers(product) {
  return (product.retailers || []).filter((retailer) => !isUnapprovedRetailer(retailer))
}

function productCard(product) {
  const dims = product.dimensions
  const retailers = visibleRetailers(product)
    .map(
      (r) =>
        `<a class="button button-secondary" href="${escapeHtml(r.url)}" target="_blank" rel="${escapeHtml(r.rel || 'sponsored noopener')}">${escapeHtml(r.name)}</a>`,
    )
    .join('\n            ')
  const photo = productPhoto(product)

  return `<article class="product-card">
        <div class="product-media${photo ? ' has-photo' : ''}">
          ${photo}
          ${dimensionDiagram(dims)}
        </div>
        <div>
          <span class="tier tier-${escapeHtml(product.price_tier)}">${tierLabel(product.price_tier)}</span>
          <h3>${escapeHtml(productLabel(product))}</h3>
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
            <td>${escapeHtml(p.brand)}<br /><strong>${escapeHtml(productLabel(p).replace(new RegExp(`^${p.brand}\\s+`, 'i'), '') || p.name)}</strong></td>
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
  const groups = groupedGuides(guides)
  const catalog = categoryDirectoryHtml(groups, {
    hrefFor: (section) => `./${sectionPageFile(section)}`,
  })

  const body = `
      <div class="container page-hero">
        <p class="kicker">Buying guides</p>
        <h1>Spec-checked everyday comparisons</h1>
        <p class="lede">Choose a category, then compare dimensions, capacity, and price tiers. No cart. No checkout.</p>
      </div>
      <div class="container section">
        ${catalog}
      </div>`

  return pageShell({
    title: 'Guides · PickWise',
    description:
      'Spec-checked buying guides for everyday gear — home, tech, garage, auto, pet, and more.',
    pathPrefix: '../',
    active: 'guides',
    body,
  })
}

function homePage(guides) {
  const groups = groupedGuides(guides)
  const catalog = categoryDirectoryHtml(groups, {
    hrefFor: (section) => `guides/${sectionPageFile(section)}`,
  })

  const body = `
      <section class="hero-bleed" aria-label="PickWise">
        <div class="hero-visual" aria-hidden="true">
          <img src="images/placeholders/hero-kitchen.svg" alt="" width="1600" height="1000" />
        </div>
        <div class="container hero">
          <p class="hero-brand">PickWise</p>
          <h1>Buy for the specs you need — not the claim in the ad.</h1>
          <p class="lede">Spec-checked buying guides for everyday gear — exact dimensions, capacity, and Budget / Mid / Premium tiers before you buy. No cart.</p>
          <div class="cta-row">
            <a class="button button-primary" href="guides/index.html">Browse guides</a>
            <a class="button button-secondary" href="about.html">How we review</a>
          </div>
        </div>
      </section>
      <section class="container section" id="catalog">
        <div class="section-head">
          <h2>Browse by category</h2>
          <p>${escapeHtml(guidesIntroCopy(guides.length))}</p>
        </div>
        ${catalog}
      </section>`

  return pageShell({
    title: 'PickWise — Spec-checked everyday buying guides',
    description:
      'Spec-checked buying guides for everyday gear — exact dimensions, capacity, and specs before you buy.',
    pathPrefix: '',
    active: 'home',
    body,
  })
}

checkProductPhotos()

const guides = loadGuides()

writeFileSync(resolve(root, 'index.html'), homePage(guides))
writeFileSync(resolve(guidesDir, 'index.html'), guidesIndex(guides))

const { groups: sectionGroups, subcategoryCount } = writeSectionPages(guides)

for (const guide of guides) {
  writeFileSync(resolve(guidesDir, `${guide.slug}.html`), guidePage(guide))
}

const subcategoryNote =
  subcategoryCount === 0
    ? 'no subcategory pages'
    : `${subcategoryCount} subcategory page${subcategoryCount === 1 ? '' : 's'}`
console.log(
  `Generated home + guides index + ${sectionGroups.length} section pages + ${subcategoryNote} + ${guides.length} guide pages.`,
)
