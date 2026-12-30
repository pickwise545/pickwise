const SITE_CODE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/

export function normalizeSiteCode(value) {
  return String(value || '')
    .trim()
    .toLowerCase()
}

export function isConfiguredSiteCode(value) {
  return SITE_CODE.test(normalizeSiteCode(value))
}

export function retailerKeyFromHost(hostname) {
  const host = String(hostname || '')
    .trim()
    .toLowerCase()
    .replace(/\.$/, '')

  if (!host) return 'unknown'
  if (host === 'amzn.to' || /(^|\.)amazon\./.test(host) || host.endsWith('.amazon.com')) {
    return 'amazon'
  }
  if (/(^|\.)walmart\./.test(host) || host === 'walmart.com') return 'walmart'
  if (/(^|\.)target\./.test(host) || host === 'target.com') return 'target'

  return host.replace(/^www\./, '')
}

export function outboundEventPath(hostname) {
  return `outbound-${retailerKeyFromHost(hostname)}`
}

export function isOutboundHttpUrl(href, pageHost) {
  try {
    const url = new URL(href, 'https://pickwise.invalid/')
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return false
    if (url.hostname === 'pickwise.invalid') return false
    return url.host !== pageHost
  } catch {
    return false
  }
}
