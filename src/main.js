import './styles.css'

const toggle = document.querySelector('.nav-toggle')
const nav = document.querySelector('.site-nav')

if (toggle && nav) {
  toggle.addEventListener('click', () => {
    const open = nav.classList.toggle('is-open')
    toggle.setAttribute('aria-expanded', String(open))
  })
}

const path = window.location.pathname.replace(/\/$/, '') || '/'
document.querySelectorAll('.site-nav a').forEach((link) => {
  const href = link.getAttribute('href')
  if (!href) return
  const normalized = href.replace(/\/$/, '') || '/'
  if (normalized === path || (normalized !== '/' && path.endsWith(normalized))) {
    link.setAttribute('aria-current', 'page')
  }
})
