import { expect, test } from '@playwright/test'
import { login, pick } from './helpers'

test.beforeEach(({ page }) => login(page))

test('新增、搜尋與刪除設備', async ({ page }) => {
  await page.goto('/devices/new')
  await page.fill('input[name=name]', '書房 NAS')
  await pick(page, page.getByTestId('type-select'), 'NAS')
  await page.getByText('年', { exact: true }).click()
  await page.fill('input[name=serial_number]', 'NAS-SN-001')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByText('請填寫購買日或將精確度設為不詳')).toBeVisible()
  const dateInput = page.locator('.n-form-item', { hasText: '購買日' }).locator('.n-date-picker input')
  await dateInput.fill('2019')
  await dateInput.press('Enter')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: '書房 NAS' })).toBeVisible()
  // 購買日在桌面的「購買與保固」分頁
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '購買與保固' }).click()
  await expect(page.getByText('2019 年', { exact: true })).toBeVisible()

  await page.goto('/devices')
  await page.getByLabel('搜尋設備').fill('nas-sn')
  await expect(page.getByTestId('device-table')).toContainText('書房 NAS')
  await page.getByLabel('搜尋設備').fill('不存在的設備')
  await expect(page.getByText('沒有符合條件的設備')).toBeVisible()

  await page.getByLabel('搜尋設備').fill('書房')
  await page.getByRole('link', { name: '書房 NAS' }).click()
  // 刪除在「更多」選單
  await page.getByRole('button', { name: '更多' }).click()
  await page.getByRole('menuitem', { name: '刪除設備' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '刪除' }).click()
  // 回到清單時會還原剛才的搜尋關鍵字（瀏覽期間保留篩選），所以網址可能帶 ?q=
  await expect(page).toHaveURL(/\/devices(\?|$)/)
  await expect(page.getByText('書房 NAS')).toHaveCount(0)
})

test('硬碟安裝於 NAS 時無法刪除 NAS', async ({ page }) => {
  await page.goto('/devices/new')
  await page.fill('input[name=name]', 'NAS-1')
  await pick(page, page.getByTestId('type-select'), 'NAS')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: 'NAS-1' })).toBeVisible()
  const nasUrl = page.url()

  await page.goto('/devices/new')
  await page.fill('input[name=name]', '硬碟 A')
  await pick(page, page.getByTestId('type-select'), '硬碟')
  await pick(page, page.locator('.n-form-item', { hasText: '安裝於' }).locator('.n-base-selection'), 'NAS-1（NAS）')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('navigation', { name: '安裝位置' })).toContainText('NAS-1')

  await page.goto(nasUrl)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '關聯設備' }).click()
  await expect(page.getByTestId('children')).toContainText('硬碟 A')
  // 刪除在「更多」選單
  await page.getByRole('button', { name: '更多' }).click()
  await page.getByRole('menuitem', { name: '刪除設備' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '刪除' }).click()
  await expect(page.locator('.n-message')).toContainText('硬碟 A')
})
