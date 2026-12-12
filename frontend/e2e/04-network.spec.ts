import { expect, test } from '@playwright/test'
import { login, pick } from './helpers'

test.beforeEach(({ page }) => login(page))

test('為新手機登記私人 MAC 並取得建議 IP', async ({ page }) => {
  await page.goto('/devices/new')
  await page.fill('input[name=name]', '測試手機')
  await pick(page, page.getByTestId('type-select'), '行動裝置')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: '測試手機' })).toBeVisible()

  // 桌面的網卡在「網路介面」分頁
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '網路介面' }).click()
  await page.getByRole('button', { name: '新增網卡' }).click()
  await page.fill('input[name=label]', 'Wi-Fi')
  await page.fill('input[name=mac]', 'daa119000099')
  await expect(page.getByTestId('private-mac-hint')).toBeVisible()
  await page.getByRole('button', { name: '儲存網卡' }).click()
  const nic = page.getByTestId('interface')
  await expect(nic).toContainText('DA:A1:19:00:00:99')
  await expect(nic).toContainText('私人隨機 MAC')

  await nic.getByRole('button', { name: '新增 IP' }).click()
  await page.getByRole('button', { name: '建議 IP' }).click()
  await expect(page.locator('input[name=ip]')).toHaveValue(/^192\.168\.50\.(5\d|[6-9]\d)$/)
  const suggested = await page.locator('input[name=ip]').inputValue()
  await page.getByRole('button', { name: '儲存 IP' }).click()
  await expect(nic).toContainText(suggested)
  await expect(nic).toContainText('行動')
})

test('重複 MAC 即時提示佔用的設備', async ({ page }) => {
  await page.goto('/devices/new')
  await page.fill('input[name=name]', '另一台平板')
  await pick(page, page.getByTestId('type-select'), '行動裝置')
  await page.getByRole('button', { name: '新增設備' }).click()
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '網路介面' }).click()
  await page.getByRole('button', { name: '新增網卡' }).click()
  await page.fill('input[name=mac]', 'DA-A1-19-00-00-99')
  await expect(page.getByText('已被「測試手機」使用')).toBeVisible()
})
