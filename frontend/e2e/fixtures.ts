import { test as base, type Page } from '@playwright/test'
import { ensureAdmin, login } from './helpers'

export { expect } from '@playwright/test'

// 可單獨執行的測試檔由此匯入 test，不必先跑 01-auth。01 與尚未遷移的舊檔仍用 @playwright/test，
// 首次設定流程才測得到。
// 以下 fixture 都刻意用 test 範圍：Playwright 會把 worker 範圍 fixture 不同的檔案分到另一組、
// 排在其他檔案之後執行，打亂仍依賴檔名順序的舊檔（例如 27 用 17 的設備、40 用 39 的服務）。
export const test = base.extend<{ adminReady: void; setupPage: Page }>({
  // 用獨立的 request context 查詢與建帳，不把建帳得到的 session 帶進案例。
  adminReady: async ({ playwright, baseURL }, use) => {
    const request = await playwright.request.newContext({ baseURL })
    await ensureAdmin(request)
    await request.dispose()
    await use()
  },

  // 案例拿到的 page 已用自己的 session 登入並停在首頁。
  page: async ({ page, adminReady: _ }, use) => {
    await login(page)
    await use(page)
  },

  // 給 beforeAll 建立前置資料用的已登入頁面；內建的 page 不能在 beforeAll 使用。
  setupPage: async ({ browser, adminReady: _ }, use) => {
    const page = await browser.newPage()
    await login(page)
    await use(page)
    await page.close()
  },
})
