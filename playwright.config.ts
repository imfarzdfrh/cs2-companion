import { defineConfig, devices } from '@playwright/test'
export default defineConfig({
  testDir: 'tests/e2e',
  use: { baseURL: 'http://localhost:3000' },
  webServer: [
    { command: 'pnpm dev:mobile', url: 'http://localhost:3000', reuseExistingServer: !process.env.CI },
    { command: 'pnpm dev:website', url: 'http://localhost:3001', reuseExistingServer: !process.env.CI },
  ],
  projects: [{ name: 'mobile-chromium', use: { ...devices['Pixel 7'] } }],
  reporter: 'list',
})
