import { existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineNuxtModule } from '@nuxt/kit'

const packageDirectory = dirname(fileURLToPath(import.meta.url))
const sharedStylesheet = resolve(packageDirectory, 'typography.css')
const fontDirectory = resolve(packageDirectory, 'fonts')
const preloadLinks = [
  {
    rel: 'preload',
    href: '/fonts/barlow-condensed-5.3.1-latin-400-normal.woff2',
    as: 'font',
    type: 'font/woff2',
    crossorigin: 'anonymous',
  },
  {
    rel: 'preload',
    href: '/fonts/barlow-condensed-5.3.1-latin-800-normal.woff2',
    as: 'font',
    type: 'font/woff2',
    crossorigin: 'anonymous',
  },
]

export default defineNuxtModule({
  meta: {
    name: 'cs2-shared-typography',
    configKey: 'cs2Typography',
  },
  setup(_options, nuxt) {
    const publicAssets = (nuxt.options.nitro.publicAssets ||= [])
    if (!publicAssets.some((asset) => asset.baseURL === '/fonts')) {
      publicAssets.push({ dir: fontDirectory, baseURL: '/fonts', maxAge: 31_536_000 })
    }

    nuxt.options.css ||= []
    if (!nuxt.options.css.includes(sharedStylesheet)) {
      nuxt.options.css.unshift(sharedStylesheet)
    }

    const appStylesheet = resolve(nuxt.options.rootDir, 'app/assets/typography.css')
    if (existsSync(appStylesheet) && !nuxt.options.css.includes(appStylesheet)) {
      nuxt.options.css.push(appStylesheet)
    }

    const links = (nuxt.options.app.head.link ||= [])
    for (const preload of preloadLinks) {
      if (!links.some((link) => typeof link !== 'string' && link.href === preload.href)) {
        links.push(preload)
      }
    }
  },
})
