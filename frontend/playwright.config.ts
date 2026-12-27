import { defineConfig } from '@playwright/test'

const [api, app] = ['http://127.0.0.1:8011', 'http://127.0.0.1:5181']

/** The real frontend and backend; only GitHub and the AI model are faked. Needs the Postgres of docker-compose. */
export default defineConfig({
  testDir: 'e2e',
  workers: 1, // they share one database
  timeout: 30_000,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: { baseURL: app, channel: process.env.BROWSER ?? 'chrome', trace: 'retain-on-failure' },
  webServer: [
    { command: 'uv run --no-sync python -m tests.demo_server', cwd: '../backend', url: `${api}/api/v1/health`, timeout: 60_000 },
    { command: 'npm run build && npx vite preview --port 5181 --strictPort --host 127.0.0.1', url: app, env: { API_URL: api }, timeout: 120_000 },
  ],
})
