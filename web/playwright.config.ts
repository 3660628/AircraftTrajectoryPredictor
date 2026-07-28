import { defineConfig, devices } from '@playwright/test'

const packaged = process.env.ATP_E2E_PACKAGED === '1'
const port = packaged ? 8000 : 4173

export default defineConfig({
  testDir: './e2e',
  fullyParallel: !packaged,
  workers: packaged ? 1 : undefined,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'on-first-retry',
  },
  webServer: packaged
    ? {
        command: 'uv run --no-sync python ../scripts/run_packaged_e2e_server.py',
        cwd: '.',
        port,
        reuseExistingServer: false,
        timeout: 120_000,
      }
    : {
        command: 'npm run preview -- --host 127.0.0.1',
        port,
        reuseExistingServer: true,
      },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
