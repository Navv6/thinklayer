import { defineConfig } from '@playwright/test'

const port = process.env.STUDIO_PORT ?? '8798'
export default defineConfig({
  testDir: 'e2e', workers: 1, timeout: 60_000, reporter: 'list', outputDir: 'test-results/runs',
  globalSetup: './e2e/login.ts',
  use: { storageState: 'test-results/login.json', baseURL: `http://127.0.0.1:${port}`, viewport: { width: 1440, height: 900 }, locale: 'ko-KR', timezoneId: 'Asia/Seoul' },
  webServer: { command: 'e2e/server.sh', url: `http://127.0.0.1:${port}/`, env: { STUDIO_PORT: port, THINKLAYER_STUDIO_KEY: 'e2e' }, timeout: 60_000 },
})
