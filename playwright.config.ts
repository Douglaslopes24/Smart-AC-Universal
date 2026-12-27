import { existsSync } from 'node:fs'
import { defineConfig } from '@playwright/test'
// Em ambientes com navegador já instalado, usa esse; no resto, o que o Playwright baixar.
const chromium = process.env.CHROMIUM_PATH ?? '/opt/pw-browsers/chromium'
export default defineConfig({
  testDir: 'tests/e2e', timeout: 45000, fullyParallel: true, reporter: 'list', workers: 4,
  use: { baseURL: 'http://localhost:4180', viewport: { width: 390, height: 844 }, locale: 'pt-BR', launchOptions: existsSync(chromium) ? { executablePath: chromium } : {} },
  webServer: { command: 'npx vite preview --port 4180 --strictPort --bypass-lock', url: 'http://localhost:4180', reuseExistingServer: true },
})
