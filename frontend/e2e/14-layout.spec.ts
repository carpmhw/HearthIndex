import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

// 內容區左右兩側到可用區域邊緣的距離（可用區域＝側欄右側到視窗右緣）
async function contentGaps(page: Page): Promise<{ left: number; right: number }> {
  return page.locator('main.content').evaluate((el) => {
    const box = el.getBoundingClientRect()
    const area = el.parentElement!.getBoundingClientRect()
    const sidebar = document.querySelector('[data-testid="sidebar"]')!.getBoundingClientRect()
    return { left: box.left - sidebar.right, right: area.right - box.right }
  })
}

test('寬螢幕上內容區在側欄右側置中，展開與收合都一樣', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 900 })
  await login(page)
  await page.goto('/devices')

  const expanded = await contentGaps(page)
  expect(expanded.left).toBeGreaterThan(100)
  expect(Math.abs(expanded.left - expanded.right)).toBeLessThanOrEqual(1)

  await page.getByRole('button', { name: '收合側欄' }).click()
  await expect(page.getByRole('button', { name: '展開側欄' })).toBeVisible()
  const collapsed = await contentGaps(page)
  expect(Math.abs(collapsed.left - collapsed.right)).toBeLessThanOrEqual(1)
  await page.getByRole('button', { name: '展開側欄' }).click()
})

test('側欄放不下時捲軸為細版且使用側欄配色', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 520 })
  await login(page)
  const sidebar = page.getByTestId('sidebar')
  expect(await sidebar.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
  const style = await sidebar.evaluate((el) => {
    const s = getComputedStyle(el)
    return { width: s.scrollbarWidth, color: s.scrollbarColor }
  })
  expect(style.width).toBe('thin')
  expect(style.color).not.toBe('auto')
})
