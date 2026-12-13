import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

// Naive 的 NModal 會被移到 body 底下，元件的 scoped 樣式套不到；寬度必須由全域樣式控制。
async function dialogWidth(page: Page, title: string): Promise<number> {
  // 關閉的對話框可能仍在淡出，以標題指定要量的那一個
  const card = page.locator('.n-modal').filter({ hasText: title, visible: true })
  await expect(card).toHaveCount(1)
  // 開啟動畫會縮放卡片，boundingBox 會量到縮小中的寬度；offsetWidth 是不受 transform 影響的版面寬度
  return card.evaluate((el) => (el as HTMLElement).offsetWidth)
}

test.beforeEach(({ page }) => login(page))

test('桌面上對話框依尺寸限制寬度，不會撐滿整個視窗', async ({ page }) => {
  await page.goto('/access')
  await page.getByRole('button', { name: '新增存取網址' }).click()
  expect(await dialogWidth(page, '新增存取網址')).toBeLessThanOrEqual(600)
  await page.keyboard.press('Escape')

  // 服務表單含逐列的連接埠編輯，使用大尺寸
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  const service = await dialogWidth(page, '新增服務')
  expect(service).toBeGreaterThan(600)
  expect(service).toBeLessThanOrEqual(860)
  await page.keyboard.press('Escape')

  await page.goto('/device-types')
  await page.getByRole('button', { name: '新增類別' }).click()
  expect(await dialogWidth(page, '新增類別')).toBeLessThanOrEqual(460)
  await page.keyboard.press('Escape')

  await page.getByTestId('category-電源').getByRole('button', { name: 'UPS' }).click()
  const wide = await dialogWidth(page, '編輯類型：UPS')
  expect(wide).toBeGreaterThan(600)
  expect(wide).toBeLessThanOrEqual(860)
})

test('手機上對話框左右各留邊距', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 760 })
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  expect(await dialogWidth(page, '新增服務')).toBeLessThanOrEqual(336)
})
