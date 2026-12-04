import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.beforeEach(({ page }) => login(page))

test('新增類型並為 UPS 新增日期欄位', async ({ page }) => {
  await page.goto('/device-types')
  const hosts = page.getByTestId('category-主機')
  await hosts.getByRole('button', { name: '新增類型' }).click()
  await page.fill('input[name=type-name]', '樹莓派')
  await page.getByRole('button', { name: '儲存類型' }).click()
  await expect(hosts.getByRole('button', { name: '樹莓派' })).toBeVisible()

  const power = page.getByTestId('category-電源')
  await power.getByRole('button', { name: 'UPS' }).click()
  await page.getByRole('button', { name: '新增欄位' }).click()
  const row = page.getByTestId('field-row').last()
  await row.getByLabel('顯示名稱').fill('安裝日')
  await row.getByLabel('識別鍵').fill('installed_on')
  await row.getByLabel('資料型別').click()
  await page.locator('.n-base-select-option', { hasText: '日期' }).click()
  await page.getByRole('button', { name: '儲存類型' }).click()
  await expect(power).toContainText('安裝日')
})
