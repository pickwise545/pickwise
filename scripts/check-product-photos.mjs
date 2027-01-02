import { createHash } from 'node:crypto'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const dataDir = resolve(root, 'data')
const publicDir = resolve(root, 'public')
const registryPath = resolve(dataDir, 'verified-product-photos.json')

function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex')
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
}

export function checkProductPhotos() {
  if (!existsSync(registryPath)) {
    throw new Error('Missing data/verified-product-photos.json')
  }
  const registry = JSON.parse(readFileSync(registryPath, 'utf8'))
  const verified = Array.isArray(registry.products) ? registry.products : []
  const byKey = new Map()
  for (const row of verified) {
    const key = `${row.brand}\0${row.name}\0${row.image}`
    byKey.set(key, row)
  }

  const errors = []
  const seenHash = new Map()

  for (const guide of loadGuides()) {
    for (const product of guide.products) {
      const image = String(product.image || '').trim()
      if (!image) continue
      const label = `${guide.slug}: ${product.brand} ${product.name}`
      if (/^https?:\/\//i.test(image) || image.startsWith('//')) {
        errors.push(`${label} uses a remote image URL`)
        continue
      }
      if (!image.startsWith('images/products/')) {
        errors.push(`${label} image is not under images/products/`)
        continue
      }
      const file = resolve(publicDir, image)
      if (!existsSync(file)) {
        errors.push(`${label} image file is missing: ${image}`)
        continue
      }
      const hash = sha256(readFileSync(file))
      const row = byKey.get(`${product.brand}\0${product.name}\0${image}`)
      if (!row) {
        errors.push(`${label} photo is not in the verified registry`)
        continue
      }
      if (row.sha256 !== hash) {
        errors.push(`${label} photo hash does not match the verified registry`)
      }
      if (!String(row.source || '').startsWith('https://')) {
        errors.push(`${label} verified source must be an https manufacturer URL`)
      }
      const prior = seenHash.get(hash)
      if (prior && prior !== label) {
        errors.push(`${label} reuses the same photo bytes as ${prior}`)
      } else {
        seenHash.set(hash, label)
      }
    }
  }

  if (errors.length) {
    const err = new Error(`Product photo check failed:\n- ${errors.join('\n- ')}`)
    err.errors = errors
    throw err
  }
  return { checked: verified.length }
}

const isDirect = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)
if (isDirect) {
  const result = checkProductPhotos()
  console.log(`Verified ${result.checked} product photos.`)
}
