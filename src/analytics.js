import { GOATCOUNTER_SITE } from './analytics-config.js'
import {
  isConfiguredSiteCode,
  isOutboundHttpUrl,
  normalizeSiteCode,
  outboundEventPath,
} from './analytics-helpers.js'

const queued = []
let listening = false

function pageHost() {
  return window.location.host
}

function productNameFor(link) {
  const card = link.closest('.product-card')
  const heading = card?.querySelector('h3')
  return heading ? heading.textContent.trim() : ''
}

function eventTitle(link, url) {
  const label = (link.textContent || '').trim() || url.hostname
  const product = productNameFor(link)
  const path = window.location.pathname
  return [label, product, path].filter(Boolean).join(' · ').slice(0, 200)
}

function flushQueue() {
  if (!window.goatcounter || typeof window.goatcounter.count !== 'function') return
  while (queued.length) {
    window.goatcounter.count(queued.shift())
  }
}

function sendEvent(path, title) {
  const payload = { path, title, event: true }
  if (window.goatcounter && typeof window.goatcounter.count === 'function') {
    window.goatcounter.count(payload)
    return
  }
  queued.push(payload)
}

function onDocumentClick(event) {
  const link = event.target instanceof Element ? event.target.closest('a[href]') : null
  if (!link) return

  const href = link.getAttribute('href')
  if (!href || !isOutboundHttpUrl(href, pageHost())) return

  let url
  try {
    url = new URL(href, window.location.href)
  } catch {
    return
  }

  sendEvent(outboundEventPath(url.hostname), eventTitle(link, url))
}

function bindOutboundClicks() {
  if (listening) return
  listening = true
  document.addEventListener('click', onDocumentClick, true)
}

function loadGoatCounter(site) {
  window.goatcounter = window.goatcounter || {}
  window.goatcounter.no_events = true

  const script = document.createElement('script')
  script.async = true
  script.src = 'https://gc.zgo.at/count.js'
  script.dataset.goatcounter = `https://${site}.goatcounter.com/count`
  script.addEventListener('load', flushQueue)
  document.head.appendChild(script)
}

export function startAnalytics() {
  const site = normalizeSiteCode(GOATCOUNTER_SITE)
  if (!isConfiguredSiteCode(site)) return

  const host = window.location.hostname
  if (host === 'localhost' || host === '127.0.0.1') return

  loadGoatCounter(site)
  bindOutboundClicks()
}
