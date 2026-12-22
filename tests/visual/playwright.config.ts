import { defineConfig, devices } from '@playwright/test'

// Screenshot capture (capture.spec.ts) and UI metrics (metrics.spec.ts). The app must already be served
// at BASE_URL (default: the mobile dev server) with the default API base
// http://localhost:8000, which is intercepted by the fixtures.
const executablePath = process.env.PW_CHROMIUM_PATH

export default defineConfig({
  testDir: '.',
  testMatch: ['capture.spec.ts', 'metrics.spec.ts'],
  workers: 1,
  reporter: [['line']],
  outputDir: '../../test-results/visual',
  use: {
    ...devices['Pixel 7'],
    baseURL: process.env.BASE_URL || 'http://localhost:3000',
    deviceScaleFactor: 1,
    launchOptions: executablePath
      ? { executablePath, args: ['--no-sandbox', '--no-zygote'] }
      : undefined,
  },
})
