export function escapeHtml(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

export function pageShell({
  title,
  description,
  pathPrefix = '',
  active = '',
  body,
  extraHead = '',
}) {
  const prefix = pathPrefix
  const nav = [
    ['Home', `${prefix}index.html`, 'home'],
    ['Guides', `${prefix}guides/index.html`, 'guides'],
    ['About', `${prefix}about.html`, 'about'],
    ['Contact', `${prefix}contact.html`, 'contact'],
  ]
    .map(
      ([label, href, key]) =>
        `<a href="${href}"${active === key ? ' aria-current="page"' : ''}>${label}</a>`,
    )
    .join('\n          ')

  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>${escapeHtml(title)}</title>
    <meta name="description" content="${escapeHtml(description)}" />
    <link rel="icon" type="image/png" href="${prefix}images/pickwise-avatar.png" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,400;0,9..40,500;0,9..40,600;0,9..40,700;1,9..40,400&family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&display=swap" rel="stylesheet" />
    ${extraHead}
    <script type="module" src="${prefix}src/main.js"></script>
  </head>
  <body>
    <a class="skip-link" href="#main">Skip to content</a>
    <header class="site-header">
      <div class="header-inner">
        <a class="brand" href="${prefix}index.html">
          <img src="${prefix}images/pickwise-avatar.png" width="36" height="36" alt="" />
          PickWise
        </a>
        <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav">Menu</button>
        <nav id="site-nav" class="site-nav" aria-label="Primary">
          ${nav}
        </nav>
      </div>
    </header>
    <main id="main">
      ${body}
    </main>
    <footer class="site-footer">
      <div class="footer-inner">
        <nav class="footer-nav" aria-label="Footer">
          <a href="${prefix}guides/index.html">Guides</a>
          <a href="${prefix}about.html">About</a>
          <a href="${prefix}contact.html">Contact</a>
          <a href="${prefix}privacy.html">Privacy</a>
          <a href="${prefix}affiliate-disclosure.html">Affiliate Disclosure</a>
        </nav>
        <p class="footer-copy">© ${new Date().getFullYear()} PickWise (@pickwise545). Spec-checked buying guides for everyday gear — no cart, no checkout.</p>
      </div>
    </footer>
  </body>
</html>
`
}

export function tierLabel(tier) {
  if (tier === 'budget') return 'Budget'
  if (tier === 'premium') return 'Premium'
  return 'Mid'
}
