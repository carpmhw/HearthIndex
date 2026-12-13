import { expect, test, type Locator, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// 服務清單的資訊層級與卡片／列表檢視。「呈現主機甲」跑「呈現-Gitea」:3000 與「呈現-cAdvisor」:8080，
// 「呈現主機乙」另跑同名的「呈現-cAdvisor」（沒有 Port、尚未登記入口）。
// https://git.present.example.com/ 同一網址有兩條路徑：內網直接連線、外網經站台 `/` 的 Nginx。
// cAdvisor（甲）另有一條很長的內網網址，用來檢查窄螢幕換行。
const LONG_URL = 'https://cadvisor-with-a-very-long-subdomain-for-wrapping.present.example.com/containers/docker/some/really/long/path/'
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const services = (await (await page.request.get('/api/services?q=呈現-')).json()) as { id: number; name: string; host: { name: string } }[]
  if (services.length) {
    for (const s of services) ids[`${s.name}@${s.host.name}`] = s.id
    await page.close()
    return
  }
  const vm = await typeId(page, '虛擬機')
  const hostA = (await apiPost(page, '/api/devices', { name: '呈現主機甲', type_id: vm })).id
  const hostB = (await apiPost(page, '/api/devices', { name: '呈現主機乙', type_id: vm })).id
  const gitea = (await apiPost(page, '/api/services', { name: '呈現-Gitea', host_device_id: hostA, ports: [{ host_port: 3000, transport: 'tcp', app_protocol: 'http' }] })).id
  const cadvisorA = (await apiPost(page, '/api/services', { name: '呈現-cAdvisor', host_device_id: hostA, ports: [{ host_port: 8080, transport: 'tcp', app_protocol: 'http' }] })).id
  const cadvisorB = (await apiPost(page, '/api/services', { name: '呈現-cAdvisor', host_device_id: hostB })).id
  const site = (await apiPost(page, '/api/nginx-sites', { host_device_id: hostA, server_name: 'git.present.example.com' })).id
  await apiPost(page, `/api/nginx-sites/${site}/locations`, { path: '/', service_id: gitea })
  await apiPost(page, '/api/access-endpoints', {
    url: 'https://git.present.example.com/',
    routes: [
      { scope: 'internal', method: 'direct', service_id: gitea },
      { scope: 'external', method: 'nginx', nginx_site_id: site },
    ],
  })
  await apiPost(page, '/api/access-endpoints', { url: LONG_URL, routes: [{ scope: 'internal', method: 'direct', service_id: cadvisorA }] })
  Object.assign(ids, { '呈現-Gitea@呈現主機甲': gitea, '呈現-cAdvisor@呈現主機甲': cadvisorA, '呈現-cAdvisor@呈現主機乙': cadvisorB })
  await page.close()
})

test.beforeEach(async ({ page }) => {
  await login(page)
  // 每個測試從預設條件與卡片檢視開始
  await page.evaluate(() => sessionStorage.clear())
})

async function search(page: Page, q: string) {
  await page.goto('/services')
  await page.getByRole('textbox', { name: '搜尋服務' }).fill(q)
}

// Naive 的按鈕式單選把原生 radio 藏起來，以使用者實際點的按鈕標籤切換
async function chooseView(page: Page, name: '卡片' | '列表') {
  await page.locator('.n-radio-button').filter({ hasText: name }).click()
}

// 卡片或列表中代表某筆服務的區塊（卡片是 li，列表是 tr）
function serviceItem(page: Page, id: number): Locator {
  return page.locator(`[data-service-id="${id}"]`)
}

// 檢查一筆服務的兩條同網址路徑都各自標示範圍與方式，且網址可開啟
async function expectTwoRoutes(item: Locator) {
  const entries = item.getByTestId('access-entry')
  await expect(entries).toHaveCount(2)
  const internal = entries.filter({ hasText: '內網' })
  const external = entries.filter({ hasText: '外網' })
  await expect(internal).toContainText('直接連線')
  await expect(external).toContainText('Nginx')
  for (const e of [internal, external]) {
    const link = e.getByRole('link', { name: 'https://git.present.example.com/' })
    await expect(link).toHaveAttribute('href', 'https://git.present.example.com/')
    await expect(link).toHaveAttribute('target', '_blank')
  }
}

test('卡片逐條標示同網址的兩條路徑，並分行顯示名稱、部署與主機', async ({ page }) => {
  await search(page, '呈現-Gitea')
  const card = serviceItem(page, ids['呈現-Gitea@呈現主機甲'])
  await expect(card.getByRole('link', { name: '呈現-Gitea' })).toHaveAttribute('href', `/services/${ids['呈現-Gitea@呈現主機甲']}`)
  await expect(card.getByTestId('service-summary')).toContainText('Docker')
  await expect(card.getByTestId('service-summary')).toContainText('內外網皆可')
  await expect(card.getByTestId('service-host')).toContainText('主機')
  await expect(card.getByTestId('service-host').getByRole('link', { name: '呈現主機甲' })).toBeVisible()
  await expect(card.getByTestId('service-port')).toContainText('3000')
  await expectTwoRoutes(card)
})

test('切換列表後條件、順序與路徑標籤不變，返回仍是列表並可逐筆導覽', async ({ page }) => {
  await search(page, '呈現-')
  const cards = page.getByTestId('service-list').locator('> li')
  await expect(cards).toHaveCount(3)
  const order = await cards.evaluateAll((els) => els.map((el) => el.getAttribute('data-service-id')))

  await chooseView(page, '列表')
  const rows = page.getByTestId('service-table').locator('tbody > tr')
  await expect(rows).toHaveCount(3)
  expect(await rows.evaluateAll((els) => els.map((el) => el.getAttribute('data-service-id')))).toEqual(order)
  await expect(page.getByRole('textbox', { name: '搜尋服務' })).toHaveValue('呈現-')
  await expectTwoRoutes(serviceItem(page, ids['呈現-Gitea@呈現主機甲']))

  await serviceItem(page, Number(order[1])).getByRole('link', { name: /^呈現-/ }).click()
  await expect(page.getByTestId('sequence-position')).toHaveText('第 2／3 筆')
  await page.getByRole('link', { name: '回到清單' }).click()
  await expect(page.getByTestId('service-table')).toBeVisible()
  await expect(page.getByRole('radio', { name: '列表' })).toBeChecked()

  await page.reload()
  await expect(page.getByTestId('service-table').locator('tbody > tr')).toHaveCount(3)
  // 清除篩選不改變檢視方式
  await page.getByRole('button', { name: '清除篩選' }).click()
  await expect(page.getByTestId('service-table')).toBeVisible()
})

test('舊版分頁狀態沒有檢視方式時回到卡片', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => sessionStorage.setItem('hearthindex.serviceList.filters', JSON.stringify({ v: 2, q: '呈現-', host_device_id: null, deploy_method: null, scope: null, via: null })))
  await page.goto('/services')
  await expect(page.getByTestId('service-list').locator('> li')).toHaveCount(3)
  await expect(page.getByRole('radio', { name: '卡片' })).toBeChecked()
})

for (const theme of ['light', 'dark'] as const) {
  test(`360px（${theme}）辨識同名服務的主機，未登記入口與長網址不撐寬頁面`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    await search(page, '呈現-cAdvisor')
    for (const view of ['卡片', '列表'] as const) {
      await chooseView(page, view)
      const a = serviceItem(page, ids['呈現-cAdvisor@呈現主機甲'])
      const b = serviceItem(page, ids['呈現-cAdvisor@呈現主機乙'])
      await expect(a.getByTestId('service-host')).toContainText('呈現主機甲')
      await expect(b.getByTestId('service-host')).toContainText('呈現主機乙')
      await expect(b.getByTestId('access-empty')).toHaveText('未設定存取網址')
      await expect(a.getByRole('link', { name: LONG_URL })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
      await page.screenshot({ path: `test-results/services-${view === '卡片' ? 'cards' : 'list'}-360-${theme}.png`, fullPage: true })
    }
  })
}

test('篩選說明可用鍵盤開啟，提供同一路徑規則', async ({ page }) => {
  await page.goto('/services')
  const help = page.getByRole('button', { name: '篩選說明' })
  await help.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByTestId('filter-help')).toContainText('同一條路徑')
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('filter-help')).toHaveCount(0)
})

test.describe('觸控', () => {
  test.use({ hasTouch: true, viewport: { width: 360, height: 800 } })

  test('篩選說明可用點觸開啟', async ({ page }) => {
    await page.goto('/services')
    await page.getByRole('button', { name: '篩選說明' }).tap()
    await expect(page.getByTestId('filter-help')).toContainText('同一條路徑')
  })
})

test('桌面截圖：卡片與列表（淺色、深色）', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  for (const theme of ['light', 'dark'] as const) {
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    await search(page, '呈現-')
    for (const view of ['卡片', '列表'] as const) {
      await chooseView(page, view)
      await expect(serviceItem(page, ids['呈現-Gitea@呈現主機甲'])).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
      await page.screenshot({ path: `test-results/services-${view === '卡片' ? 'cards' : 'list'}-desktop-${theme}.png`, fullPage: true })
    }
  }
})
