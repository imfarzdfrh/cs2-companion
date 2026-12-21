import tailwindcss from '@tailwindcss/vite'
export default defineNuxtConfig({
  compatibilityDate: '2026-10-01',
  devtools: { enabled: false },
  modules: ['@nuxt/eslint'],
  css: ['~/assets/main.css'],
  nitro: {
    publicAssets: [{ dir: '../../packages/ui/fonts', baseURL: '/fonts', maxAge: 31_536_000 }],
  },
  vite: { plugins: [tailwindcss()] },
  runtimeConfig: {
    public: {
      apiBase: process.env.NUXT_PUBLIC_API_BASE || 'http://localhost:8000',
      mobileUrl: process.env.NUXT_PUBLIC_MOBILE_URL || 'http://localhost:3000',
    },
  },
  app: {
    head: {
      title: 'CS2 Companion',
      link: [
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
      ],
      meta: [{ name: 'description', content: 'Your stats. Your progress. Your game.' }],
    },
  },
})
