import tailwindcss from '@tailwindcss/vite'
export default defineNuxtConfig({
  compatibilityDate: '2026-10-01',
  devtools: { enabled: false },
  ssr: false,
  modules: ['@nuxt/eslint', '@pinia/nuxt', '../../packages/ui/nuxt-typography.mjs'],
  css: [
    '~/assets/main.css',
    '~/assets/tactical.css',
    '~/assets/bottom-nav.css',
    '~/assets/recent-matches.css',
    '~/assets/match-history.css',
    '~/assets/profile.css',
    '~/assets/pull-to-refresh.css',
  ],
  vite: {
    plugins: [tailwindcss()],
    server: { allowedHosts: ['.e2b.app'] },
  },
  runtimeConfig: {
    public: {
      apiBase: process.env.NUXT_PUBLIC_API_BASE || 'http://localhost:8000',
      mobileUrl: process.env.NUXT_PUBLIC_MOBILE_URL || 'http://localhost:3000',
    },
  },
  app: {
    head: {
      title: 'CS2 Companion',
      link: [{ rel: 'icon', type: 'image/png', sizes: '192x192', href: '/brand/cs2-icon.png' }],
      htmlAttrs: { lang: 'en' },
      meta: [
        { name: 'description', content: 'Your stats. Your progress. Your game.' },
        { name: 'viewport', content: 'width=device-width, initial-scale=1, viewport-fit=cover' },
        { name: 'theme-color', content: '#0c111b' },
        { name: 'color-scheme', content: 'dark light' },
      ],
    },
  },
})
