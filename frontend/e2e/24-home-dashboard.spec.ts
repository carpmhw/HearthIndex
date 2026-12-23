import type { Page, Route } from '@playwright/test'
import { expect, test } from './fixtures'
import { ensureNamed, pick, typeId } from './helpers'

// 首頁摘要、待辦優先順序與網段配置率。
// e2e 共用同一個資料庫，總數無法剛好是規格情境的數字，因此精確數字以攔截 API 回應的固定資料驗證；
// 另有不攔截的測試，核對首頁數字與 API 實際結果一致。本檔可單獨執行，自備一台設備供位置篩選與實際數字使用；
// 網段用資料遷移建立的預設網段。
const PLACE = '首頁測試區'

// 規格情境：使用中兩台（一台在線且兩張網卡、一台未知）、閒置離線一台；已淘汰的設備預設清單本來就不回傳
const DEVICES = [
  { id: 9001, name: 'HD-在線', status: 'active', online_status: 'online', type_name: 'NAS', icon: 'nas', interfaces: [{}, {}] },
  { id: 9002, name: 'HD-未知', status: 'active', online_status: 'unknown', type_name: 'IoT', icon: 'smart_home', interfaces: [] },
  { id: 9003, name: 'HD-閒置', status: 'idle', online_status: 'offline', type_name: 'IoT', icon: 'smart_home', interfaces: [{}] },
]
const DISCOVERED = Array.from({ length: 6 }, (_, i) => ({
  id: 9100 + i,
  mac: `02:00:00:00:00:0${i}`,
  is_private_mac: false,
  vendor: null,
  last_ip: `192.168.50.${200 + i}`,
}))
const ANOMALIES = [
  { assignment_id: 9201, device_id: 9001, device_name: 'HD-在線', ip: '192.168.50.20', observed_ip: '192.168.50.120' },
  { assignment_id: 9202, device_id: 9002, device_name: 'HD-未知', ip: '192.168.50.21', observed_ip: '192.168.50.121' },
]
const UPCOMING = [
  { source_type: 'renewal', source_id: 9301, due_date: '2027-01-10', title: 'HD-網域甲', kind_label: '網域', auto_renew: false, days_left: 20, link: '/renewals' },
  { source_type: 'renewal', source_id: 9302, due_date: '2027-01-20', title: 'HD-網域乙', kind_label: '網域', auto_renew: false, days_left: 30, link: '/renewals' },
]
const NETWORKS = [
  { id: 9401, name: '家用內網（很長的網段名稱用來測試窄螢幕換行）', cidr: '192.168.50.0/24', notes: null, zones: [], assignment_count: 127 },
  { id: 9402, name: '點對點', cidr: '10.0.0.0/30', notes: null, zones: [], assignment_count: 0 },
]

type Fixture = { summary?: unknown; devices?: unknown; discovered?: unknown; anomalies?: unknown; upcoming?: unknown; pending?: unknown; networks?: unknown }
const PATHS: Record<keyof Fixture, string> = {
  summary: '/api/home/devices',
  devices: '/api/devices',
  discovered: '/api/discovered-hosts',
  anomalies: '/api/ip-anomalies',
  upcoming: '/api/reminders/upcoming',
  pending: '/api/devices/pending',
  networks: '/api/networks',
}

// 以固定資料回應首頁讀取的 GET 請求，並記錄各來源被請求的次數
async function mockHome(page: Page, fixture: Fixture) {
  const counts: Record<string, number> = {}
  const urls: string[] = []
  await page.route(
    (url) => Object.values(PATHS).includes(url.pathname),
    async (route: Route) => {
      const url = new URL(route.request().url())
      const key = (Object.keys(PATHS) as (keyof Fixture)[]).find((k) => PATHS[k] === url.pathname)!
      if (route.request().method() !== 'GET' || fixture[key] === undefined) return route.continue()
      counts[key] = (counts[key] ?? 0) + 1
      urls.push(url.pathname + url.search)
      await route.fulfill({ json: fixture[key] })
    },
  )
  return { counts, urls }
}

const FULL: Fixture = { summary: { total: 3, online: 1 }, devices: DEVICES, discovered: DISCOVERED, anomalies: ANOMALIES, upcoming: UPCOMING, pending: [], networks: NETWORKS }

function summary(page: Page, key: string) {
  return page.getByTestId(`summary-${key}`)
}

test.beforeAll(async ({ setupPage: page }) => {
  await ensureNamed(page, '/api/devices', { name: 'HD-實際設備', type_id: await typeId(page, 'IoT'), location: PLACE })
})

test.describe('設備與異常摘要', () => {
  test('依序顯示總數、在線、待確認、異常（3、1、6、2），清單已保存的篩選不影響', async ({ page }) => {
    // 先在設備清單保存一個位置篩選
    await page.goto('/devices')
    const filters = page.locator('.filters')
    await pick(page, filters.locator('.n-base-selection').filter({ hasText: '位置' }), PLACE)

    const { urls } = await mockHome(page, FULL)
    await page.goto('/')
    const values = page.getByTestId('home-summary').locator('[data-testid^="summary-"] .value')
    await expect(values).toHaveText(['3', '1', '6', '2'])
    await expect(page.getByTestId('home-summary').locator('[data-testid^="summary-"] .label')).toHaveText(['設備總數', '在線設備', '待確認設備', 'IP 異常'])
    // 首頁只讀數量，不下載設備清單；展開後讀的是無篩選的預設清單
    await page.waitForLoadState('networkidle')
    const listed = () => urls.filter((u) => u.startsWith('/api/devices?') || u === '/api/devices')
    expect(listed()).toEqual([])
    expect(urls.filter((u) => u.startsWith('/api/home/devices'))).toEqual(['/api/home/devices'])
    await summary(page, 'total').click()
    await expect(page.getByTestId('summary-detail').getByRole('link')).toHaveCount(3)
    expect(listed()).toEqual(['/api/devices'])

    await page.unrouteAll()
    await page.goto('/devices')
    await expect(page.locator('.filters .n-base-selection').filter({ hasText: PLACE })).toBeVisible()
    await page.getByRole('button', { name: '清除篩選' }).click()
  })

  test('不攔截時，摘要數字與 API 的完整結果一致', async ({ page }) => {
    const devices = (await (await page.request.get('/api/devices')).json()) as { online_status: string }[]
    const discovered = (await (await page.request.get('/api/discovered-hosts')).json()) as unknown[]
    const anomalies = (await (await page.request.get('/api/ip-anomalies')).json()) as unknown[]
    // 單獨執行時也至少有本檔的設備，避免只比對到 0 與 0
    expect(devices.length).toBeGreaterThan(0)
    await page.goto('/')
    await expect(summary(page, 'total').locator('.value')).toHaveText(String(devices.length))
    await expect(summary(page, 'online').locator('.value')).toHaveText(String(devices.filter((d) => d.online_status === 'online').length))
    await expect(summary(page, 'discovered').locator('.value')).toHaveText(String(discovered.length))
    await expect(summary(page, 'anomalies').locator('.value')).toHaveText(String(anomalies.length))
  })

  test('摘要展開設備明細，收合再展開不重抓；待確認連到清單、異常定位到首頁異常列', async ({ page }) => {
    const { counts } = await mockHome(page, FULL)
    await page.goto('/')
    const total = summary(page, 'total')
    await total.click()
    await expect(total).toHaveAttribute('aria-expanded', 'true')
    const detail = page.getByTestId('summary-detail')
    await expect(detail.getByRole('link')).toHaveText(['HD-在線', 'HD-未知', 'HD-閒置'])
    await summary(page, 'online').click()
    await expect(detail.getByRole('link')).toHaveText(['HD-在線'])
    await expect(detail.getByRole('link', { name: 'HD-在線' })).toHaveAttribute('href', '/devices/9001')
    await summary(page, 'online').click()
    await expect(detail).toHaveCount(0)
    await total.click()
    await expect(detail.getByRole('link')).toHaveCount(3)
    expect(counts.devices).toBe(1)
    expect(counts.summary).toBe(1)

    await expect(summary(page, 'discovered')).toHaveAttribute('href', '/discovered')
    await summary(page, 'anomalies').click()
    await expect(page.locator('#home-anomalies')).toBeInViewport()
  })

  test('明細讀取中與失敗都留在展開區，摘要數字不受影響；重試成功後收合再展開不重抓', async ({ page }) => {
    await mockHome(page, { ...FULL, devices: undefined })
    let requests = 0
    let release = () => {}
    const gate = new Promise<void>((resolve) => (release = resolve))
    await page.route('**/api/devices', async (route) => {
      requests++
      if (requests > 1) return route.fulfill({ json: DEVICES })
      await gate
      await route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '設備讀取失敗', field: null, conflicts: [] } } })
    })
    await page.goto('/')
    await summary(page, 'total').click()
    const detail = page.getByTestId('summary-detail')
    await expect(detail).toHaveAttribute('aria-busy', 'true')
    await expect(detail).not.toContainText('目前沒有')
    // 讀取中切換到在線設備，沿用同一個請求
    await summary(page, 'online').click()
    release()
    await expect(detail.getByRole('alert')).toContainText('設備讀取失敗')
    expect(requests).toBe(1)
    await expect(summary(page, 'total').locator('.value')).toHaveText('3')
    await expect(summary(page, 'online').locator('.value')).toHaveText('1')

    await detail.getByRole('button', { name: '重試' }).click()
    await expect(detail.getByRole('link')).toHaveText(['HD-在線'])
    await summary(page, 'online').click()
    await summary(page, 'total').click()
    await expect(detail.getByRole('link')).toHaveCount(3)
    expect(requests).toBe(2)
  })

  test('展開時清單已與先前的數量不同：摘要數字同步成明細的結果', async ({ page }) => {
    await mockHome(page, { ...FULL, summary: { total: 5, online: 4 } })
    await page.goto('/')
    await expect(summary(page, 'total').locator('.value')).toHaveText('5')
    await summary(page, 'total').click()
    await expect(page.getByTestId('summary-detail').getByRole('link')).toHaveCount(3)
    await expect(summary(page, 'total').locator('.value')).toHaveText('3')
    await expect(summary(page, 'online').locator('.value')).toHaveText('1')
  })
})

test.describe('分區載入', () => {
  test('單一來源失敗不顯示零、其他區塊照常；重試只重抓失敗來源，搜尋仍可用', async ({ page }) => {
    let failDevices = true
    let failNetworks = true
    const { counts } = await mockHome(page, { discovered: DISCOVERED, anomalies: ANOMALIES, upcoming: UPCOMING, pending: [] })
    const requests: Record<string, number> = { devices: 0, networks: 0 }
    await page.route('**/api/home/devices', async (route) => {
      requests.devices++
      if (failDevices) return route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '設備讀取失敗', field: null, conflicts: [] } } })
      await route.fulfill({ json: { total: 3, online: 1 } })
    })
    await page.route('**/api/networks', async (route) => {
      requests.networks++
      if (failNetworks) return route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '網段讀取失敗', field: null, conflicts: [] } } })
      await route.fulfill({ json: [] })
    })
    await page.goto('/')

    // 設備失敗：總數與在線都標示無法載入，不顯示 0
    for (const key of ['total', 'online']) {
      await expect(summary(page, key)).toContainText('無法載入')
      await expect(summary(page, key).locator('.value')).not.toHaveText('0')
    }
    await expect(summary(page, 'discovered').locator('.value')).toHaveText('6')
    const networks = page.getByTestId('home-networks')
    await expect(networks).toContainText('網段讀取失敗')

    // 重試網段：只重抓網段；成功且確實沒有網段時顯示未設定
    failNetworks = false
    await networks.getByRole('button', { name: '重試' }).click()
    await expect(networks).toContainText('尚未設定網段')
    expect(requests).toEqual({ devices: 1, networks: 2 })
    expect(counts.discovered).toBe(1)

    failDevices = false
    await page.getByTestId('devices-error').getByRole('button', { name: '重試' }).click()
    await expect(summary(page, 'total').locator('.value')).toHaveText('3')
    expect(requests).toEqual({ devices: 2, networks: 2 })

    await page.getByRole('textbox', { name: '找設備' }).fill('NAS')
    await page.getByRole('button', { name: '搜尋', exact: true }).click()
    await expect(page).toHaveURL('/devices?q=NAS')
    await page.getByRole('button', { name: '清除篩選' }).click()
  })
})

test.describe('待辦', () => {
  function todoTitles(page: Page) {
    return page.getByTestId('home-todos').locator('section h2')
  }

  test('有資料的區塊依異常、待確認、到期、待補排序，空區塊縮為簡短提示排在後面', async ({ page }) => {
    await mockHome(page, { ...FULL, discovered: [] })
    await page.goto('/')
    await expect(todoTitles(page)).toHaveText(['IP 異常', '未來 60 天到期', '待確認設備', '待補資料'])
    const anomalies = page.locator('#home-anomalies')
    await expect(anomalies.getByRole('link', { name: 'HD-未知' })).toHaveAttribute('href', '/devices/9002')
    // 空區塊只有名稱、0 與入口
    const empty = page.getByTestId('todo-discovered')
    await expect(empty).toHaveClass(/compact/)
    await expect(empty).toContainText('0')
    await expect(empty.getByRole('link', { name: /待確認設備/ })).toHaveAttribute('href', '/discovered')
  })

  test('全部為空時四區都縮成簡短提示', async ({ page }) => {
    await mockHome(page, { ...FULL, discovered: [], anomalies: [], upcoming: [], pending: [] })
    await page.goto('/')
    await expect(todoTitles(page)).toHaveText(['IP 異常', '待確認設備', '未來 60 天到期', '待補資料'])
    await expect(page.getByTestId('home-todos').locator('section.compact')).toHaveCount(4)
  })

  test('已處理：失敗保留並可重試，成功移除並更新數量，最後一筆後顯示空狀態', async ({ page }) => {
    await mockHome(page, FULL)
    let fail = true
    await page.route('**/api/reminders/ack', (route) =>
      fail ? route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '標記失敗', field: null, conflicts: [] } } }) : route.fulfill({ status: 204, body: '' }),
    )
    await page.goto('/')
    const section = page.getByTestId('todo-upcoming')
    await section.locator('li', { hasText: 'HD-網域甲' }).getByRole('button', { name: '已處理' }).click()
    await expect(page.locator('.n-message')).toContainText('標記失敗')
    await expect(section.locator('li')).toHaveCount(2)
    await expect(section.locator('.count')).toHaveText('2')

    fail = false
    await section.locator('li', { hasText: 'HD-網域甲' }).getByRole('button', { name: '已處理' }).click()
    await expect(section.locator('li')).toHaveCount(1)
    await expect(section.locator('.count')).toHaveText('1')
    await section.locator('li', { hasText: 'HD-網域乙' }).getByRole('button', { name: '已處理' }).click()
    await expect(section).toHaveClass(/compact/)
    await expect(section).toContainText('0')
  })
})

test.describe('網段配置率', () => {
  test('/24 的 127／254 為 50%、/30 容量為 2；不逐網段抓取地址', async ({ page }) => {
    const overviewRequests: string[] = []
    page.on('request', (r) => {
      if (/\/api\/networks\/\d+\/overview/.test(r.url())) overviewRequests.push(r.url())
    })
    await mockHome(page, FULL)
    await page.goto('/')
    const rows = page.getByTestId('home-networks').locator('li')
    await expect(rows.nth(0)).toContainText('192.168.50.0/24')
    await expect(rows.nth(0)).toContainText('127／254')
    await expect(rows.nth(0)).toContainText('50%')
    await expect(rows.nth(0).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50')
    await expect(rows.nth(1)).toContainText('0／2')
    await expect(rows.nth(1)).toContainText('0%')
    await expect(rows.nth(0).getByRole('link')).toHaveAttribute('href', '/ip-overview?network=9401')
    expect(overviewRequests).toEqual([])
  })

  test('網段連結進入該網段的 IP 總覽', async ({ page }) => {
    const networks = (await (await page.request.get('/api/networks')).json()) as { id: number; name: string }[]
    await page.goto('/')
    await page.getByTestId('home-networks').getByRole('link', { name: new RegExp(networks[0].name) }).click()
    await expect(page).toHaveURL(new RegExp(`/ip-overview\\?network=${networks[0].id}`))
    await expect(page.getByLabel('網段', { exact: true }).first()).toBeVisible()
  })
})

test.describe('版面與鍵盤', () => {
  test('鍵盤順序：新增設備、搜尋、摘要、待辦、網段', async ({ page }) => {
    await mockHome(page, FULL)
    await page.goto('/')
    await page.getByRole('button', { name: '新增設備' }).focus()
    const order: string[] = []
    for (let i = 0; i < 8; i++) {
      await page.keyboard.press('Tab')
      order.push(await page.evaluate(() => (document.activeElement as HTMLElement).closest('[data-region]')?.getAttribute('data-region') ?? 'other'))
    }
    // 區域依序出現，不會跳回前面
    const seen = order.filter((r, i) => r !== order[i - 1])
    expect(seen.slice(0, 3)).toEqual(['search', 'summary', 'todos'])
  })

  test('360px 摘要二乘二、觸控區至少 44px，無整頁溢出', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    await mockHome(page, FULL)
    await page.goto('/')
    const cards = page.getByTestId('home-summary').locator('[data-testid^="summary-"]')
    const boxes = await Promise.all([0, 1, 2, 3].map(async (i) => (await cards.nth(i).boundingBox())!))
    expect(Math.abs(boxes[0].y - boxes[1].y)).toBeLessThan(2)
    expect(Math.abs(boxes[2].y - boxes[3].y)).toBeLessThan(2)
    expect(boxes[2].y).toBeGreaterThan(boxes[0].y + boxes[0].height - 1)
    for (const b of boxes) expect(b.height).toBeGreaterThanOrEqual(44)
    // 手機上待辦在網段之前
    const todos = (await page.getByTestId('home-todos').boundingBox())!
    const networks = (await page.getByTestId('home-networks').boundingBox())!
    expect(todos.y).toBeLessThan(networks.y)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  })
})
