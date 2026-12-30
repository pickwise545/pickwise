import './styles.css'
import { startAnalytics } from './analytics.js'

startAnalytics()

const toggle = document.querySelector('.nav-toggle')
const nav = document.querySelector('.site-nav')

if (toggle && nav) {
  toggle.addEventListener('click', () => {
    const open = nav.classList.toggle('is-open')
    toggle.setAttribute('aria-expanded', String(open))
  })
}

const base = (import.meta.env.BASE_URL || '/').replace(/\/$/, '')
const path = window.location.pathname.replace(/\/$/, '') || '/'

document.querySelectorAll('.site-nav a').forEach((link) => {
  const href = link.getAttribute('href')
  if (!href || href.startsWith('http')) return

  const resolved = new URL(href, window.location.href).pathname.replace(/\/$/, '') || '/'
  const current = path.endsWith('/index.html') ? path.slice(0, -10) || '/' : path
  const target = resolved.endsWith('/index.html') ? resolved.slice(0, -10) || '/' : resolved

  if (target === current || (base && target === `${base}` && (current === base || current === `${base}/index.html`))) {
    link.setAttribute('aria-current', 'page')
  }
})
