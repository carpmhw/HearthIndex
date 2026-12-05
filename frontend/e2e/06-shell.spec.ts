import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.use({ viewport: { width: 360, height: 760 } })

test('手機寬度下無水平溢出，可由首頁進入待補資料', async ({ page }) => {
  await login(page)
  await expect(page.getByTestId('pending-count')).toBeVisible()
  for (const url of ['/', '/devices', '/networks', '/device-types', '/devices/1', '/import']) {
    await page.goto(url)
    await page.waitForLoadState('networkidle')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
    expect(overflow, `${url} 不應水平溢出`).toBe(false)
  }
  await page.goto('/')
  await page.getByRole('link', { name: /待補資料/ }).click()
  await expect(page).toHaveURL('/devices/pending')
  await expect(page.getByTestId('pending-list')).toBeVisible()

  await page.getByRole('button', { name: '開啟選單' }).click()
  await page.getByRole('dialog').getByRole('link', { name: '網段與分區' }).click()
  await expect(page).toHaveURL('/networks')
})

test('網站圖示與 manifest 可取得', async ({ page }) => {
  // 找不到檔案時 SPA fallback 也會回 200（index.html），因此必須檢查內容型別才算真的取得檔案。
  const expected: Record<string, string> = {
    '/favicon.svg': 'image/svg+xml',
    '/apple-touch-icon.png': 'image/png',
    '/icon-192.png': 'image/png',
    '/icon-512.png': 'image/png',
    '/manifest.webmanifest': 'application/manifest+json',
  }
  for (const [path, type] of Object.entries(expected)) {
    const response = await page.request.get(path)
    expect(response.status(), path).toBe(200)
    expect(response.headers()['content-type'], path).toContain(type)
  }
  const manifest = await (await page.request.get('/manifest.webmanifest')).json()
  expect(manifest.name).toBe('HearthIndex')
  // Android 需要 maskable 圖示才會滿版顯示，否則會把圖縮進白色圓底
  expect(manifest.icons.map((i: { purpose: string }) => i.purpose)).toContain('maskable')
})
