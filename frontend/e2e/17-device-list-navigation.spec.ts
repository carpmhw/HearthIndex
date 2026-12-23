import type { Page } from '@playwright/test'
import { expect, test } from './fixtures'
import { apiPost, ensureNamed, pick, typeId } from './helpers'

// 本檔可單獨執行。共用設備都放在這個位置，篩選位置就只剩這三台（清單依名稱排序：導覽-A、B、C）；
// 案例只讀取它們，27 號也會用到，不可修改或改名。
const PLACE = '導覽測試區'
const NAMES = ['導覽-A', '導覽-B', '導覽-C']

function filterSelect(page: Page, placeholder: string) {
  return page.locator('.filters .n-base-selection').filter({ hasText: placeholder })
}

function tableRows(page: Page) {
  return page.getByTestId('device-table').locator('tbody tr')
}

// 先清空可能被記住的關鍵字，再套用類別與位置；兩組設備都是三台
async function filterToPlace(page: Page, place = PLACE) {
  await page.goto('/devices')
  await page.getByRole('textbox', { name: '搜尋設備' }).fill('')
  await pick(page, filterSelect(page, '類別'), '終端')
  await pick(page, filterSelect(page, '位置'), place)
  await expect(tableRows(page)).toHaveCount(3)
}

const ids: Record<string, number> = {}

test.beforeAll(async ({ setupPage: page }) => {
  const iot = await typeId(page, 'IoT')
  for (const name of NAMES) {
    ids[name] = await ensureNamed(page, '/api/devices', { name, type_id: iot, location: PLACE })
  }
  // 篩選範圍外的設備，確保「有沒有套用篩選」看得出差別
  ids['導覽-範圍外'] = await ensureNamed(page, '/api/devices', { name: '導覽-範圍外', type_id: iot })
})

test('篩選條件在離開清單後保留，首頁搜尋只套關鍵字，可清除', async ({ page }) => {
  await filterToPlace(page)

  await page.getByRole('link', { name: '導覽-B' }).click()
  await expect(page).toHaveURL(`/devices/${ids['導覽-B']}`)
  await page.getByTestId('sidebar').getByRole('link', { name: '設備', exact: true }).click()
  await expect(tableRows(page)).toHaveCount(3)
  await expect(filterSelect(page, PLACE)).toBeVisible()

  // 首頁搜尋：只以關鍵字查詢，其他條件清空
  await page.goto('/')
  await page.locator('#home-search').fill('導覽-A')
  await page.getByRole('button', { name: '搜尋', exact: true }).click()
  await expect(tableRows(page)).toHaveCount(1)
  await expect(filterSelect(page, '位置')).toBeVisible()

  // 清除篩選後，離開再回來仍是預設條件
  await filterToPlace(page)
  await page.getByRole('button', { name: '清除篩選' }).click()
  await expect(filterSelect(page, '位置')).toBeVisible()
  await expect(filterSelect(page, '類別')).toBeVisible()
  await page.goto('/')
  await page.getByTestId('sidebar').getByRole('link', { name: '設備', exact: true }).click()
  await expect(tableRows(page)).not.toHaveCount(3)
  await expect(filterSelect(page, '位置')).toBeVisible()
})

test('輸入關鍵字時搜尋框不失焦', async ({ page }) => {
  await page.goto('/devices')
  const input = page.getByRole('textbox', { name: '搜尋設備' })
  await input.click()
  await page.keyboard.type('導覽', { delay: 30 })
  await page.waitForTimeout(500)
  await page.keyboard.type('-A')
  await expect(input).toBeFocused()
  await expect(input).toHaveValue('導覽-A')
})

test('詳情頁依篩選結果逐台瀏覽', async ({ page }) => {
  await filterToPlace(page)
  await page.getByRole('link', { name: '導覽-B' }).click()
  const nav = page.getByTestId('sequence-nav')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 2／3 台')
  await nav.getByRole('button', { name: '下一台' }).click()
  await expect(page).toHaveURL(`/devices/${ids['導覽-C']}`)
  await expect(page.locator('.page-title')).toContainText('導覽-C')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 3／3 台')
  await expect(nav.getByRole('button', { name: '下一台' })).toBeDisabled()
  await nav.getByRole('button', { name: '上一台' }).click()
  await expect(page).toHaveURL(`/devices/${ids['導覽-B']}`)

  await nav.getByRole('link', { name: '回到清單' }).click()
  await expect(tableRows(page)).toHaveCount(3)
})

test('編輯頁「儲存並編輯下一台」逐台補資料', async ({ page }) => {
  // 會修改設備，用本案例獨有的三台；名稱帶時間，重複執行也不會沿用改過的資料
  const run = Date.now()
  const place = `編輯測試區-${run}`
  const iot = await typeId(page, 'IoT')
  const [a, b, c] = ['A', 'B', 'C'].map((suffix) => `編輯-${run}-${suffix}`)
  const own: Record<string, number> = {}
  for (const name of [a, b, c]) own[name] = (await apiPost(page, '/api/devices', { name, type_id: iot, location: place })).id
  await filterToPlace(page, place)
  await page.goto(`/devices/${own[a]}/edit`)
  const nav = page.getByTestId('sequence-nav')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 1／3 台')
  // 編輯頁不提供不儲存就切換的上一台／下一台
  await expect(nav.getByRole('button', { name: '下一台' })).toHaveCount(0)
  await expect(nav.getByRole('button', { name: '上一台' })).toHaveCount(0)

  await page.locator('input[name="model"]').fill('M-A')
  await page.getByRole('button', { name: '儲存並編輯下一台' }).click()
  await expect(page).toHaveURL(`/devices/${own[b]}/edit`)
  await expect(page.locator('input[name="name"]')).toHaveValue(b)
  await expect(page.locator('input[name="model"]')).toHaveValue('')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 2／3 台')
  const saved = await (await page.request.get(`/api/devices/${own[a]}`)).json()
  expect(saved.model).toBe('M-A')

  // 儲存失敗時留在原頁
  await page.locator('input[name="name"]').fill('')
  await page.getByRole('button', { name: '儲存並編輯下一台' }).click()
  await expect(page).toHaveURL(`/devices/${own[b]}/edit`)
  await expect(page.locator('.n-form-item-feedback').first()).toBeVisible()

  await page.goto(`/devices/${own[c]}/edit`)
  await expect(page.getByRole('button', { name: '儲存並編輯下一台' })).toBeDisabled()
})

test('不是從清單結果進入的設備不顯示位置', async ({ page }) => {
  await filterToPlace(page)
  await page.goto(`/devices/${ids['導覽-範圍外']}`)
  const nav = page.getByTestId('sequence-nav')
  await expect(nav.getByRole('link', { name: '回到清單' })).toBeVisible()
  await expect(nav.getByTestId('sequence-position')).toHaveCount(0)
  await expect(nav.getByRole('button', { name: '下一台' })).toHaveCount(0)
})
