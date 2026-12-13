import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 服務清單的條件記憶與逐筆導覽。本檔建立專用主機與「服導-A／B／C」（清單依名稱排序），
// 另一台主機上的「服導-Z」用來確認主機篩選確實被還原；依賴 09 號建立的 Nginx 站台與 Tunnel。
const HOST = '服導主機'
const NAMES = ['服導-A', '服導-B', '服導-C']

const ids: Record<string, number> = {}

function hostSelect(page: Page, text: string) {
  return page.locator('.filters .n-base-selection').filter({ hasText: text })
}

function items(page: Page) {
  return page.getByTestId('service-list').locator('> li')
}

// 以關鍵字與執行主機篩出本檔的三筆服務
async function filterToHost(page: Page) {
  await page.goto('/services')
  await page.getByRole('textbox', { name: '搜尋服務' }).fill('服導-')
  await pick(page, hostSelect(page, '執行主機'), HOST)
  await expect(items(page)).toHaveCount(3)
}

// 測試失敗後 worker 會重啟並重跑 beforeAll；已存在的同名資料沿用，避免重複造成後續誤判
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const iot = await typeId(page, 'IoT')
  const existing = async (path: string, name: string) =>
    ((await (await page.request.get(`${path}?q=${encodeURIComponent(name)}`)).json()) as { id: number; name: string }[]).find((x) => x.name === name)
  const ensureDevice = async (name: string) => (await existing('/api/devices', name)) ?? (await apiPost(page, '/api/devices', { name, type_id: iot }))
  const ensureService = async (name: string, host: number) =>
    ((await existing('/api/services', name)) ?? (await apiPost(page, '/api/services', { name, host_device_id: host }))).id
  const host = await ensureDevice(HOST)
  const other = await ensureDevice('服導其他主機')
  for (const name of NAMES) ids[name] = await ensureService(name, host.id)
  ids['服導-Z'] = await ensureService('服導-Z', other.id)
  await page.close()
})

test.beforeEach(({ page }) => login(page))

test('篩選後逐筆檢閱，回到清單、重新整理與側欄重入都保留條件', async ({ page }) => {
  await filterToHost(page)
  await page.getByRole('link', { name: '服導-B' }).click()
  await expect(page).toHaveURL(`/services/${ids['服導-B']}`)
  const nav = page.getByTestId('sequence-nav')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 2／3 筆')

  await nav.getByRole('button', { name: '下一筆' }).click()
  await expect(page).toHaveURL(`/services/${ids['服導-C']}`)
  await expect(page.locator('.page-title')).toHaveText('服導-C')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 3／3 筆')
  await expect(nav.getByRole('button', { name: '下一筆' })).toBeDisabled()
  await expect(nav.getByRole('button', { name: '上一筆' })).toBeEnabled()

  // 鍵盤操作：Tab 到上一筆並以 Enter 觸發
  await nav.getByRole('button', { name: '上一筆' }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(`/services/${ids['服導-B']}`)
  await nav.getByRole('button', { name: '上一筆' }).click()
  await expect(page.locator('.page-title')).toHaveText('服導-A')
  await expect(nav.getByTestId('sequence-position')).toHaveText('第 1／3 筆')
  await expect(nav.getByRole('button', { name: '上一筆' })).toBeDisabled()

  await nav.getByRole('link', { name: '回到清單' }).click()
  await expect(page).toHaveURL('/services')
  await expect(items(page)).toHaveCount(3)
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('服導-')
  await expect(hostSelect(page, HOST)).toBeVisible()

  await page.reload()
  await expect(items(page)).toHaveCount(3)
  await expect(hostSelect(page, HOST)).toBeVisible()

  await page.goto('/')
  await page.getByTestId('sidebar').getByRole('link', { name: '服務', exact: true }).click()
  await expect(items(page)).toHaveCount(3)
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('服導-')
})

test('直接開啟不在結果中的服務只顯示回到清單', async ({ page }) => {
  await filterToHost(page)
  await page.goto(`/services/${ids['服導-Z']}`)
  await expect(page.locator('.page-title')).toHaveText('服導-Z')
  const nav = page.getByTestId('sequence-nav')
  await expect(nav.getByRole('link', { name: '回到清單' })).toBeVisible()
  await expect(nav.getByTestId('sequence-position')).toHaveCount(0)
  await expect(nav.getByRole('button', { name: '下一筆' })).toHaveCount(0)
  await nav.getByRole('link', { name: '回到清單' }).click()
  await expect(items(page)).toHaveCount(3)
})

test('清除篩選後重入是預設條件', async ({ page }) => {
  await filterToHost(page)
  await page.getByRole('button', { name: '清除篩選' }).click()
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('')
  await expect(hostSelect(page, '執行主機')).toBeVisible()
  await page.goto('/')
  await page.getByTestId('sidebar').getByRole('link', { name: '服務', exact: true }).click()
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('')
  await expect(page.getByRole('link', { name: '服導-Z' })).toBeVisible()
  // 舊的三筆順序失效，改以預設條件的全部結果為準
  const total = ((await (await page.request.get('/api/services')).json()) as unknown[]).length
  await page.goto(`/services/${ids['服導-B']}`)
  await expect(page.locator('.page-title')).toHaveText('服導-B')
  await expect(page.getByTestId('sequence-position')).toHaveText(new RegExp(`^第 \\d+／${total} 筆$`))
})

test('以書籤直接開啟明細只提供回到清單', async ({ page }) => {
  await page.goto(`/services/${ids['服導-B']}`)
  await expect(page.locator('.page-title')).toHaveText('服導-B')
  await expect(page.getByTestId('sequence-position')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '上一筆' })).toHaveCount(0)
  await page.getByRole('link', { name: '回到清單' }).click()
  await expect(page).toHaveURL('/services')
  await expect(page.getByRole('link', { name: '服導-Z' })).toBeVisible()
})

test('分頁儲存損壞時以預設條件查詢', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => {
    sessionStorage.setItem('hearthindex.serviceList.filters', '{oops')
    sessionStorage.setItem('hearthindex.serviceList.sequence', '"x"')
  })
  await page.getByTestId('sidebar').getByRole('link', { name: '服務', exact: true }).click()
  await expect(page.getByRole('link', { name: '服導-Z' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('')
})

test('較慢的舊查詢回應不覆寫新結果', async ({ page }) => {
  await page.goto('/services')
  await expect(page.getByRole('link', { name: '服導-Z' })).toBeVisible()
  let release: () => void = () => {}
  const gate = new Promise<void>((r) => (release = r))
  let held = false
  await page.route('**/api/services?*', async (route) => {
    if (new URL(route.request().url()).searchParams.get('q') === '服導-') {
      held = true
      await gate
    }
    await route.continue()
  })
  const search = page.getByRole('textbox', { name: '搜尋服務' })
  await search.fill('服導-')
  await expect.poll(() => held).toBe(true)
  await search.fill('服導-A')
  await expect(items(page)).toHaveCount(1)
  release()
  await page.waitForTimeout(300)
  await expect(items(page)).toHaveCount(1)
  // 順序也以最新結果為準
  await page.getByRole('link', { name: '服導-A' }).click()
  await expect(page.getByTestId('sequence-position')).toHaveText('第 1／1 筆')
})

test('Nginx 站台與 Tunnel 明細可回到各自清單', async ({ page }) => {
  const first = async (path: string) => ((await (await page.request.get(path)).json()) as { id: number }[])[0].id
  await page.goto(`/nginx-sites/${await first('/api/nginx-sites')}`)
  const siteBack = page.getByRole('link', { name: '回到清單' })
  await siteBack.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL('/nginx-sites')

  await page.goto(`/tunnels/${await first('/api/tunnels')}`)
  await page.getByRole('link', { name: '回到清單' }).click()
  await expect(page).toHaveURL('/tunnels')
})

test('已刪除的服務提供返回重查，不自動跳到另一筆', async ({ page }) => {
  const host = (await (await page.request.get(`/api/services/${ids['服導-A']}`)).json()).host.id
  const extra = await apiPost(page, '/api/services', { name: '服導-D', host_device_id: host })
  await page.goto('/services')
  await page.getByRole('textbox', { name: '搜尋服務' }).fill('服導-')
  await pick(page, hostSelect(page, '執行主機'), HOST)
  await expect(items(page)).toHaveCount(4)
  await page.getByRole('link', { name: '服導-C' }).click()
  await expect(page.getByTestId('sequence-position')).toHaveText('第 3／4 筆')

  // 別處刪除了下一筆
  expect((await page.request.delete(`/api/services/${extra.id}`)).ok()).toBeTruthy()
  await page.getByRole('button', { name: '下一筆' }).click()
  await expect(page).toHaveURL(`/services/${extra.id}`)
  const missing = page.getByTestId('service-missing')
  await expect(missing).toContainText('這筆服務已不存在')
  await missing.getByRole('link', { name: '回到清單重新查詢' }).click()
  await expect(page).toHaveURL('/services')
  await expect(items(page)).toHaveCount(3)

  // 重查後的順序不再包含已刪除項目
  await page.getByRole('link', { name: '服導-C' }).click()
  await expect(page.getByTestId('sequence-position')).toHaveText('第 3／3 筆')
})
