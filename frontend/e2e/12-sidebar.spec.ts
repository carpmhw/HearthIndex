import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.beforeEach(({ page }) => login(page))

test('收合側欄：內容變寬、只剩圖示、仍可切頁且標示目前頁、重新整理後維持', async ({ page }) => {
  const sidebar = page.getByTestId('sidebar')
  const contentBefore = (await page.locator('main.content').boundingBox())!.width
  await expect(sidebar.getByText('網段與分區')).toBeVisible()

  await page.getByRole('button', { name: '收合側欄' }).click()
  await expect(page.getByRole('button', { name: '展開側欄' })).toHaveAttribute('aria-expanded', 'false')
  await expect.poll(async () => (await sidebar.boundingBox())!.width).toBeLessThanOrEqual(64)
  await expect.poll(async () => (await page.locator('main.content').boundingBox())!.width).toBeGreaterThan(contentBefore)
  await expect(sidebar.getByText('網段與分區')).toHaveCount(0)

  const ipLink = sidebar.getByRole('link', { name: 'IP 總覽' })
  await ipLink.hover()
  await expect(page.locator('.n-tooltip', { hasText: 'IP 總覽' })).toBeVisible()
  await ipLink.click()
  await expect(page).toHaveURL(/\/ip-overview/)
  await expect(ipLink).toHaveAttribute('aria-current', 'page')

  await page.reload()
  await expect(page.getByRole('button', { name: '展開側欄' })).toBeVisible()
  await page.getByRole('button', { name: '展開側欄' }).click()
  await expect(sidebar.getByText('網段與分區')).toBeVisible()
})

test('鍵盤聚焦收合側欄的圖示時顯示名稱', async ({ page }) => {
  await page.getByRole('button', { name: '收合側欄' }).click()
  await page.getByTestId('sidebar').getByRole('link', { name: '設備', exact: true }).focus()
  await expect(page.locator('.n-tooltip', { hasText: /^\s*設備\s*$/ })).toBeVisible()
})

test('手機寬度不受收合影響，抽屜顯示完整名稱與外觀切換', async ({ page }) => {
  await page.getByRole('button', { name: '收合側欄' }).click()
  await page.setViewportSize({ width: 360, height: 760 })
  await page.getByRole('button', { name: '開啟選單' }).click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByRole('link', { name: '網段與分區' })).toBeVisible()
  await drawer.getByRole('button', { name: '深色' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})

test('外觀切換：選深色後維持；收合時單一按鈕依序切換', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' })
  const switcher = page.getByRole('group', { name: '外觀' })
  await switcher.getByRole('button', { name: '深色' }).click()
  await expect(switcher.getByRole('button', { name: '深色' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

  await switcher.getByRole('button', { name: '淺色' }).click()
  await page.getByRole('button', { name: '收合側欄' }).click()
  const cycle = page.getByRole('button', { name: /^外觀：/ })
  await expect(cycle).toHaveAccessibleName('外觀：淺色')
  await cycle.click()
  await expect(cycle).toHaveAccessibleName('外觀：跟隨系統')
  await cycle.click()
  await expect(cycle).toHaveAccessibleName('外觀：深色')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
})
