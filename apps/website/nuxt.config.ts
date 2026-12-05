export default defineNuxtConfig({
  compatibilityDate: '2026-10-01',
  devtools: { enabled: false },
  modules: ['@nuxt/eslint'],
  css: ['~/assets/main.css'],
  runtimeConfig: { public: { mobileUrl: 'http://localhost:3000' } },
  app: { head: { title: 'CS2 Companion', meta: [{ name: 'description', content: 'Independent FACEIT statistics companion.' }] } },
})
