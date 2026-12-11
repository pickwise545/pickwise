import { defineConfig } from 'vite'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { readdirSync, existsSync } from 'node:fs'

const root = dirname(fileURLToPath(import.meta.url))
const guidesDir = resolve(root, 'guides')

function guideInputs() {
  if (!existsSync(guidesDir)) return {}
  const files = readdirSync(guidesDir).filter((f) => f.endsWith('.html'))
  return Object.fromEntries(
    files.map((f) => [`guide-${f.replace(/\.html$/, '')}`, resolve(guidesDir, f)]),
  )
}

// GitHub Pages project site uses /pickwise/. Cursor/local hosting uses /.
const pagesBase = process.env.VITE_BASE || (process.env.GITHUB_PAGES === 'true' ? '/pickwise/' : '/')

export default defineConfig({
  base: pagesBase,
  build: {
    rollupOptions: {
      input: {
        main: resolve(root, 'index.html'),
        about: resolve(root, 'about.html'),
        contact: resolve(root, 'contact.html'),
        privacy: resolve(root, 'privacy.html'),
        affiliate: resolve(root, 'affiliate-disclosure.html'),
        ...guideInputs(),
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 4317,
  },
})
