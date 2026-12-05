import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

const DARK_PAPER = 'rgb(20, 26, 35)'
const LIGHT_PAPER = 'rgb(243, 245, 248)'

// 在頁面任何腳本執行前寫入偏好，模擬「之前已選過」的使用者。
async function presetAppearance(page: Page, value: string) {
  await page.addInitScript((v) => window.localStorage.setItem('hearthindex.appearance', v), value)
}

// 記錄文件剛建立、樣式尚未繪製時的 data-theme，用來確認繪製前就已套用外觀。
async function recordEarlyTheme(page: Page) {
  await page.addInitScript(() => {
    document.addEventListener('readystatechange', () => {
      if (document.readyState === 'interactive' && !('earlyTheme' in window)) {
        ;(window as unknown as { earlyTheme: string | undefined }).earlyTheme = document.documentElement.dataset.theme
      }
    })
  })
}

test('已保存深色時，第一個畫面就是深色（含登入頁）', async ({ page }) => {
  await presetAppearance(page, 'dark')
  await recordEarlyTheme(page)
  await page.goto('/login')
  expect(await page.evaluate(() => (window as unknown as { earlyTheme?: string }).earlyTheme)).toBe('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await login(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe(DARK_PAPER)
})

test('跟隨系統時依系統深淺色顯示', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await login(page)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe(LIGHT_PAPER)
})
