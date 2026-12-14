import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  timeout: 45000,
  workers: 2,
  use: {
    baseURL: 'http://127.0.0.1:5181',
    launchOptions: { executablePath: process.env.CHROMIUM_PATH },
    reducedMotion: 'reduce',
  },
  webServer: [
    {
      command: 'uv run uvicorn tests.ui_server:app --host 127.0.0.1 --port 8011',
      cwd: '../backend',
      url: 'http://127.0.0.1:8011/api/health',
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5181 --strictPort --mode e2e --bypass-lock',
      env: { DEV_API_TARGET: 'http://127.0.0.1:8011', VITE_AUTH_MODE: 'guest', VITE_API_BASE: '' },
      url: 'http://127.0.0.1:5181',
    },
  ],
})
