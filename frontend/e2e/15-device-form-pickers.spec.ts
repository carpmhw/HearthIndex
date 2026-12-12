import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

test.beforeEach(({ page }) => login(page))

// 開啟可篩選的下拉選單並輸入文字，回傳目前列出的選項（虛擬捲動，先篩選才看得到目標）。
async function openFiltered(page: Page, testId: string, text: string) {
  await page.getByTestId(testId).click()
  await page.keyboard.type(text)
  return page.locator('.n-base-select-option')
}

test('設備表單的安裝於、供電方式與位置選單', async ({ page }) => {
  await apiPost(page, '/api/devices', { name: 'PK-NAS', type_id: await typeId(page, 'NAS') })
  await apiPost(page, '/api/devices', { name: 'PK-手機', type_id: await typeId(page, '行動裝置') })
  await apiPost(page, '/api/devices', { name: 'PK-UPS', type_id: await typeId(page, 'UPS') })
  await apiPost(page, '/api/devices', { name: 'PK-電視', type_id: await typeId(page, '娛樂'), location: '儲藏室PK' })

  // 硬碟的「安裝於」預設只列可安裝其他設備的類型，顯示全部後才出現手機
  await page.goto('/devices/new')
  await page.fill('input[name=name]', 'PK-硬碟')
  await pick(page, page.getByTestId('type-select'), '硬碟')
  let options = await openFiltered(page, 'installed-in-select', 'PK-')
  await expect(options.filter({ hasText: 'PK-NAS' })).toBeVisible()
  await expect(options.filter({ hasText: 'PK-手機' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.getByText('顯示全部設備').first().click()
  options = await openFiltered(page, 'installed-in-select', 'PK-')
  await expect(options.filter({ hasText: 'PK-手機' })).toBeVisible()
  await options.filter({ hasText: 'PK-NAS' }).click()

  // 位置不必打字，點開即可選既有位置
  await page.getByTestId('location-select').click()
  await page.locator('.n-base-select-option', { hasText: '儲藏室PK' }).click()

  // 市電不需要供電設備
  const supply = page.locator('.n-form-item', { hasText: '供電方式' })
  await supply.getByText('市電', { exact: true }).click()
  await expect(page.getByTestId('power-source-select')).toHaveCount(0)
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: 'PK-硬碟' })).toBeVisible()
  await expect(page.getByTestId('power-supply')).toHaveText('市電')
  await expect(page.getByTestId('device-summary')).toContainText('儲藏室PK')
  await expect(page.getByRole('navigation', { name: '安裝位置' })).toContainText('PK-NAS')

  // UPS 才出現供電設備選單，且預設只列 UPS；位置可輸入新值
  await page.goto('/devices/new')
  await page.fill('input[name=name]', 'PK-路由器')
  await pick(page, page.getByTestId('type-select'), '路由器')
  await page.locator('.n-form-item', { hasText: '供電方式' }).getByText('UPS', { exact: true }).click()
  options = await openFiltered(page, 'power-source-select', 'PK-')
  await expect(options.filter({ hasText: 'PK-UPS' })).toBeVisible()
  await expect(options.filter({ hasText: 'PK-NAS' })).toHaveCount(0)
  await options.filter({ hasText: 'PK-UPS' }).click()
  await page.getByTestId('location-select').click()
  await page.keyboard.type('陽台PK')
  await page.keyboard.press('Enter')
  await page.getByRole('button', { name: '新增設備' }).click()
  await expect(page.getByRole('heading', { name: 'PK-路由器' })).toBeVisible()
  await expect(page.getByTestId('power-supply')).toHaveText('PK-UPS')
  await expect(page.getByTestId('device-summary')).toContainText('陽台PK')
})

test('設備表單只在必填欄位顯示必填標記', async ({ page }) => {
  await page.goto('/devices/new')
  const marked = page.locator('.n-form-item').filter({ has: page.locator('.n-form-item-label__asterisk') })
  await expect(marked.locator('.n-form-item-label')).toHaveText([/名稱/, /類型/])
  // 類型專屬欄位依定義的必填設定顯示：硬碟的欄位都是選填
  await pick(page, page.getByTestId('type-select'), '硬碟')
  await expect(page.getByText('硬碟 專屬欄位')).toBeVisible()
  await expect(marked).toHaveCount(2)
})

test('設備類型可切換「可安裝其他設備」', async ({ page }) => {
  const categories = (await (await page.request.get('/api/device-categories')).json()) as { id: number; name: string }[]
  await apiPost(page, '/api/device-types', { category_id: categories.find((c) => c.name === '主機')!.id, name: 'PK-機櫃' })
  await page.goto('/device-types')
  await page.getByRole('button', { name: 'PK-機櫃' }).click()
  const toggle = page.getByTestId('can-host-switch')
  await expect(toggle).toHaveAttribute('aria-checked', 'false')
  await toggle.click()
  await page.getByRole('button', { name: '儲存類型' }).click()
  await expect(page.getByTestId('category-主機')).toContainText('可安裝其他設備')
  await page.getByRole('button', { name: 'PK-機櫃' }).click()
  await expect(page.getByTestId('can-host-switch')).toHaveAttribute('aria-checked', 'true')
})
