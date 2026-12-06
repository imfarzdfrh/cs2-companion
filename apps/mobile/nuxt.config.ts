export default defineNuxtConfig({
  compatibilityDate: '2026-10-01',
  ssr: false,
  devtools: { enabled: false },
  modules: ['@nuxt/eslint', '@pinia/nuxt'],
  css: ['~/assets/main.css', '~/assets/motion.css'],
  nitro: {
    devProxy: {
      '/api': { target: (process.env.BACKEND_URL || 'http://127.0.0.1:8000') + '/api', changeOrigin: true },
    },
  },
  app: { pageTransition: { name: 'app-page', mode: 'out-in' }, head: {
    title: 'CS2 Companion',
    meta: [
      { name: 'viewport', content: 'width=device-width, initial-scale=1, viewport-fit=cover' },
      { name: 'description', content: 'Your FACEIT progress, matches and companion tools.' },
    ],
  } },
})
