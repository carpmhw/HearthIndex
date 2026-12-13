import { expect, test } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

test('編輯設備的序號狀態在桌面與手機均維持單列', async ({ page }, testInfo) => {
  await login(page)
  const device = await apiPost(page, '/api/devices', { name: '序號版面測試', type_id: await typeId(page, 'NAS') })
  await page.goto(`/devices/${device.id}/edit`)
  const first = page.getByText('填寫或留空', { exact: true })
  const last = page.getByText('無序號', { exact: true })
  await expect(last).toBeVisible()
  for (const width of [1600, 360]) {
    await page.setViewportSize({ width, height: 900 })
    await last.scrollIntoViewIfNeeded()
    const box = (await last.boundingBox())!
    expect(box.y).toBe((await first.boundingBox())!.y)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    for (const theme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme: theme })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await page.screenshot({ path: testInfo.outputPath(`${width}-${theme}.png`), animations: 'disabled' })
    }
  }
})
