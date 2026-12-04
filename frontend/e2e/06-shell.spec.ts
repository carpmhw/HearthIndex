import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.use({ viewport: { width: 360, height: 760 } })

test('手機寬度下無水平溢出，可由首頁進入待補資料', async ({ page }) => {
  await login(page)
  await expect(page.getByTestId('pending-count')).toBeVisible()
  for (const url of ['/', '/devices', '/networks', '/device-types', '/devices/1']) {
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
  await page.getByRole('dialog').getByRole('link', { name: '網段與 IP' }).click()
  await expect(page).toHaveURL('/networks')
})
