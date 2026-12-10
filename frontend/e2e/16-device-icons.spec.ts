import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// 設備清單中某台設備名稱前的圖示代號（DeviceIcon 以 data-icon 標出）
function rowIcon(page: Page, name: string) {
  return page.getByTestId('device-table').locator('tr', { hasText: name }).locator('[data-icon]').first()
}

test.beforeEach(({ page }) => login(page))

test('設備圖示跟隨類型，單一設備可另外指定並改回', async ({ page }) => {
  const iot = await typeId(page, 'IoT')
  const bell = await apiPost(page, '/api/devices', { name: '圖示門鈴', type_id: iot })
  await apiPost(page, '/api/devices', { name: '圖示插座', type_id: iot })

  await page.goto('/devices')
  await expect(rowIcon(page, '圖示門鈴')).toHaveAttribute('data-icon', 'smart_home')

  await page.goto(`/devices/${bell.id}/edit`)
  await expect(page.getByTestId('icon-current')).toHaveText('跟隨類型（智慧家居）')
  await page.getByRole('button', { name: '變更圖示' }).click()
  await page.locator('[data-icon-choice="doorbell"]').click()
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  await expect(page).toHaveURL(`/devices/${bell.id}`)
  await expect(page.locator('.page-head [data-icon]')).toHaveAttribute('data-icon', 'doorbell')

  await page.goto('/devices')
  await expect(rowIcon(page, '圖示門鈴')).toHaveAttribute('data-icon', 'doorbell')
  await expect(rowIcon(page, '圖示插座')).toHaveAttribute('data-icon', 'smart_home')

  await page.goto(`/devices/${bell.id}/edit`)
  await page.getByRole('button', { name: '變更圖示' }).click()
  await page.locator('[data-icon-choice="follow"]').click()
  await page.getByRole('button', { name: '儲存', exact: true }).click()
  await expect(page).toHaveURL(`/devices/${bell.id}`)
  await page.goto('/devices')
  await expect(rowIcon(page, '圖示門鈴')).toHaveAttribute('data-icon', 'smart_home')
})

test('變更類型圖示後，跟隨類型的設備一起改變', async ({ page }) => {
  await apiPost(page, '/api/devices', { name: '圖示電視', type_id: await typeId(page, '娛樂') })

  // 改類型圖示，結束前改回，避免影響其他資料
  async function setEntertainmentIcon(icon: string) {
    await page.goto('/device-types')
    await page.getByTestId('category-終端').getByRole('button', { name: '娛樂' }).click()
    await page.locator(`[data-icon-choice="${icon}"]`).click()
    await page.getByRole('button', { name: '儲存類型' }).click()
    await expect(page.locator('.n-modal').filter({ hasText: '編輯類型' })).toBeHidden()
  }

  await setEntertainmentIcon('speaker')
  await expect(page.getByTestId('category-終端').getByRole('button', { name: '娛樂' }).locator('[data-icon]')).toHaveAttribute('data-icon', 'speaker')
  await page.goto('/devices')
  await expect(rowIcon(page, '圖示電視')).toHaveAttribute('data-icon', 'speaker')
  await setEntertainmentIcon('tv')
})
