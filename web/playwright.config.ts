import { defineConfig, devices } from '@playwright/test'
export default defineConfig({ testDir: './e2e', fullyParallel: true, use: { baseURL: 'http://127.0.0.1:4173', trace: 'on-first-retry' }, webServer: { command: 'npm run preview -- --host 127.0.0.1', port: 4173, reuseExistingServer: true }, projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }] })
