import { expect, test } from '@playwright/test'
import { login, taipeiDate } from './helpers'

test.beforeEach(({ page }) => login(page))

test('新增網域並在首頁標記已處理', async ({ page }) => {
  await page.goto('/renewals')
  await page.getByRole('button', { name: '新增到期項目' }).click()
  await page.fill('input[name=renewal-name]', 'example.com')
  const due = page.getByTestId('renewal-due').locator('input')
  await due.fill(taipeiDate(20))
  await due.press('Enter')
  await page.getByRole('button', { name: '儲存到期項目' }).click()
  const list = page.getByTestId('renewal-list')
  await expect(list).toContainText('example.com')
  await expect(list).toContainText('剩 20 天')

  await page.goto('/')
  const upcoming = page.getByTestId('upcoming-list')
  const row = upcoming.locator('li', { hasText: 'example.com' })
  await expect(row).toContainText('剩 20 天')
  await row.getByRole('button', { name: '已處理' }).click()
  await expect(upcoming.locator('li', { hasText: 'example.com' })).toHaveCount(0)
})
