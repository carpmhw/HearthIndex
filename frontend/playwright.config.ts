import { defineConfig, devices } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
// 不放在 test-results：Playwright 開跑時會清空該目錄，可能刪到伺服器正在使用的資料庫。
export const dataDir = path.join(here, '.e2e-data')
const port = Number(process.env.E2E_PORT ?? 8765)

// 端對端測試：以建置後的前端 + 真正的 FastAPI 後端執行，每次測試從空白資料庫開始。
// 測試之間共用同一個資料庫，且未改用 e2e/fixtures.ts 的舊檔仍有先後依賴（先建立管理員），因此固定單一 worker 依檔名順序執行。
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
    locale: 'zh-TW',
    timezoneId: 'Asia/Taipei',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : {
        command: `rm -rf "${dataDir}" && mkdir -p "${dataDir}" && uv --directory ../backend run uvicorn app.main:create_app --factory --host 127.0.0.1 --port ${port}`,
        url: `http://127.0.0.1:${port}/api/health`,
        reuseExistingServer: false,
        env: {
          HEARTHINDEX_DATABASE_PATH: path.join(dataDir, 'e2e.db'),
          HEARTHINDEX_STATIC_DIR: path.join(here, 'dist'),
          // 以檔案取代真實掃描與 Telegram，讓第二期流程可重現
          HEARTHINDEX_SCANNER_FIXTURE: path.join(dataDir, 'scan.json'),
          HEARTHINDEX_NOTIFY_FIXTURE: path.join(dataDir, 'notifications.jsonl'),
        },
      },
})
