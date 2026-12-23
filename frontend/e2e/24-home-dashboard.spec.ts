import type { Page, Route } from '@playwright/test'
import { expect, test } from './fixtures'
import { apiPost, ensureNamed, pick, typeId } from './helpers'

// 首頁摘要、待辦優先順序、維運狀態、近期活動與網段配置率。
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

const SCAN = { id: 9501, started_at: '2026-12-04T02:00:00Z', duration_ms: 3200, trigger: 'schedule', found_count: 12, new_count: 1, error: null }
// 起迄時間帶微秒：明細必須原樣沿用，經過 Date 轉換會變成毫秒而漏掉界線上的紀錄
const NOTIFY = { channel_configured: true, since: '2026-11-27T02:00:00.123456Z', until: '2026-12-04T02:00:00.123456Z', failed: 1 }
const ACTIVITY = [
  { kind: 'nginx', id: 9602, name: 'hd.example.com', created_at: '2026-12-04T01:50:00Z', link: '/nginx-sites/9701' },
  { kind: 'tunnel', id: 9601, name: 'HD-Tunnel', created_at: '2026-12-04T01:40:00Z', link: '/tunnels/9702' },
  { kind: 'device', id: 9001, name: 'HD-在線', created_at: '2026-12-04T01:30:00Z', link: '/devices/9001' },
]

type Fixture = { summary?: unknown; devices?: unknown; discovered?: unknown; anomalies?: unknown; upcoming?: unknown; pending?: unknown; networks?: unknown; scan?: unknown; notifications?: unknown; reviews?: unknown; activity?: unknown }
const PATHS: Record<keyof Fixture, string> = {
  summary: '/api/home/devices',
  devices: '/api/devices',
  discovered: '/api/discovered-hosts',
  anomalies: '/api/ip-anomalies',
  upcoming: '/api/reminders/upcoming',
  pending: '/api/devices/pending',
  networks: '/api/networks',
  scan: '/api/scan/runs',
  notifications: '/api/home/notifications',
  reviews: '/api/home/address-reviews',
  activity: '/api/home/activity',
}

// 以固定資料回應首頁讀取的 GET 請求，並記錄各來源被請求的次數
async function mockHome(page: Page, fixture: Fixture) {
  // fixture 登入後已停在首頁；離開該頁以中止那次載入的請求（維運與活動較晚送出），才不會被算進來。
  // 不用 networkidle：它每份文件只觸發一次，登入後的 SPA 換頁不會重新等待
  await page.goto('about:blank')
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

const FULL: Fixture = {
  summary: { total: 3, online: 1 },
  devices: DEVICES,
  discovered: DISCOVERED,
  anomalies: ANOMALIES,
  upcoming: UPCOMING,
  pending: [],
  networks: NETWORKS,
  scan: [SCAN],
  notifications: NOTIFY,
  reviews: { count: 2 },
  activity: ACTIVITY,
}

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

test.describe('維運狀態與近期活動', () => {
  const boom = (message: string) => ({ status: 500, json: { detail: { code: 'boom', message, field: null, conflicts: [] } } })

  test('列出最近掃描、通知與位址核對，各有明細入口；只讀最新一筆掃描', async ({ page }) => {
    const { urls } = await mockHome(page, FULL)
    await page.goto('/')
    const scan = page.getByTestId('ops-scan')
    await expect(scan).toContainText('找到 12 台')
    await expect(scan).toContainText('新設備 1 台')
    await expect(scan).toContainText('2026/12/04')
    await expect(scan.getByRole('link')).toHaveAttribute('href', '/scan')

    const notifications = page.getByTestId('ops-notifications')
    await expect(notifications).toContainText('管道已設定')
    await expect(notifications).not.toContainText('成功')
    await expect(notifications).toContainText('統計至 2026/12/04')
    const failed = new URL((await notifications.getByRole('link', { name: '失敗 1 筆' }).getAttribute('href'))!, 'http://localhost')
    expect(failed.pathname).toBe('/notifications')
    expect(Object.fromEntries(failed.searchParams)).toEqual({ status: 'failed', since: NOTIFY.since, until: NOTIFY.until })

    const reviews = page.getByTestId('ops-reviews')
    await expect(reviews).toContainText('2 筆待核對')
    await expect(reviews.getByRole('link')).toHaveAttribute('href', '/access#address-review')
    expect(urls.filter((u) => u.startsWith('/api/scan/runs'))).toEqual(['/api/scan/runs?limit=1'])
  })

  test('從未掃描、掃描失敗與管道未設定都有明確說明', async ({ page }) => {
    await mockHome(page, { ...FULL, scan: [], notifications: { ...NOTIFY, channel_configured: false, failed: 0 }, reviews: { count: 0 } })
    await page.goto('/')
    await expect(page.getByTestId('ops-scan')).toContainText('尚無掃描紀錄')
    await expect(page.getByTestId('ops-notifications')).toContainText('管道未設定')
    await expect(page.getByTestId('ops-notifications')).toContainText('失敗 0 筆')
    await expect(page.getByTestId('ops-reviews')).toContainText('沒有待核對的位址')

    await page.unrouteAll()
    await mockHome(page, { ...FULL, scan: [{ ...SCAN, found_count: 0, new_count: 0, error: '找不到 arp-scan' }] })
    await page.goto('/')
    await expect(page.getByTestId('ops-scan')).toContainText('掃描失敗：找不到 arp-scan')
    await expect(page.getByTestId('ops-scan')).not.toContainText('找到 0 台')
  })

  for (const [key, testId, recovered] of [
    ['scan', 'ops-scan', '找到 12 台'],
    ['notifications', 'ops-notifications', '失敗 1 筆'],
    ['reviews', 'ops-reviews', '2 筆待核對'],
    ['activity', 'home-activity', 'hd.example.com'],
  ] as const) {
    test(`${key} 單獨失敗：不顯示零，其他區塊與待辦照常，重試只重抓這一項`, async ({ page }) => {
      const { counts } = await mockHome(page, { ...FULL, [key]: undefined })
      let requests = 0
      await page.route(
        (url) => url.pathname === PATHS[key],
        (route) => (++requests === 1 ? route.fulfill(boom('讀取失敗')) : route.fulfill({ json: FULL[key] })),
      )
      await page.goto('/')
      const block = page.getByTestId(testId)
      await expect(block.getByRole('alert')).toContainText('讀取失敗')
      await expect(block).not.toContainText(/\d 筆|沒有|尚無/)
      for (const [other, text] of [
        ['ops-scan', '找到 12 台'],
        ['ops-notifications', '失敗 1 筆'],
        ['ops-reviews', '2 筆待核對'],
        ['home-activity', 'hd.example.com'],
      ]) if (other !== testId) await expect(page.getByTestId(other)).toContainText(text)
      await expect(page.getByTestId('home-todos').locator('section h2')).toHaveText(['IP 異常', '待確認設備', '未來 60 天到期', '待補資料'])
      await expect(page.getByTestId('todo-upcoming').getByRole('button', { name: '已處理' }).first()).toBeEnabled()

      const before = { ...counts }
      await block.getByRole('button', { name: '重試' }).click()
      await expect(block).toContainText(recovered)
      expect(requests).toBe(2)
      expect(counts).toEqual(before)
    })
  }

  test('摘要與待辦先讀，結束後（含失敗）才讀維運與活動，不和主要內容搶資源', async ({ page }) => {
    const { counts } = await mockHome(page, { ...FULL, summary: undefined })
    let release = () => {}
    const gate = new Promise<void>((resolve) => (release = resolve))
    await page.route('**/api/home/devices', async (route) => {
      await gate
      await route.fulfill(boom('設備讀取失敗'))
    })
    await page.goto('/')
    await expect(page.getByTestId('home-networks')).toContainText('127／254')
    await expect(summary(page, 'discovered').locator('.value')).toHaveText('6')
    for (const key of ['scan', 'notifications', 'reviews', 'activity']) expect(counts[key]).toBeUndefined()
    release()
    await expect(page.getByTestId('devices-error')).toContainText('設備讀取失敗')
    await expect(page.getByTestId('ops-scan')).toContainText('找到 12 台')
    await expect(page.getByTestId('home-activity').getByRole('listitem')).toHaveCount(3)
  })

  test('重新整理只更新維運狀態的三個來源', async ({ page }) => {
    const { counts } = await mockHome(page, FULL)
    await page.goto('/')
    await expect(page.getByTestId('ops-reviews')).toContainText('2 筆待核對')
    await expect(page.getByTestId('home-activity').getByRole('listitem')).toHaveCount(3)
    const before = { ...counts }
    await page.getByTestId('home-operations').getByRole('button', { name: '重新整理' }).click()
    await expect.poll(() => counts).toEqual({ ...before, scan: 2, notifications: 2, reviews: 2 })
    await expect(page.getByTestId('ops-reviews')).toContainText('2 筆待核對')
  })

  test('近期活動依序顯示類型、時間與站內連結；沒有活動時顯示說明', async ({ page }) => {
    await mockHome(page, FULL)
    await page.goto('/')
    const rows = page.getByTestId('home-activity').getByRole('listitem')
    await expect(rows).toHaveCount(3)
    for (const [i, type, name, href] of [
      [0, 'Nginx 設定版本', 'hd.example.com', '/nginx-sites/9701'],
      [1, 'Tunnel 設定版本', 'HD-Tunnel', '/tunnels/9702'],
      [2, '新增設備', 'HD-在線', '/devices/9001'],
    ] as const) {
      await expect(rows.nth(i)).toContainText(type)
      await expect(rows.nth(i)).toContainText('2026/12/04')
      await expect(rows.nth(i).getByRole('link', { name })).toHaveAttribute('href', href)
    }

    await page.unrouteAll()
    await mockHome(page, { ...FULL, activity: [] })
    await page.goto('/')
    await expect(page.getByTestId('home-activity')).toContainText('還沒有活動')
  })

  test('不攔截時：新增設備與站台設定版本後，版本排在設備之前', async ({ page }) => {
    const name = `HD-活動 ${Date.now()}`
    const host = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, 'IoT') })
    const domain = `hd-${Date.now()}.example.com`
    const site = await apiPost(page, '/api/nginx-sites', { host_device_id: host.id, server_name: domain })
    await apiPost(page, `/api/nginx-sites/${site.id}/snapshots`, { content: 'server { listen 80; }' })
    await page.goto('/')
    const links = page.getByTestId('home-activity').getByRole('link')
    await expect(links.nth(0)).toHaveText(domain)
    await expect(links.nth(1)).toHaveText(name)
    await links.nth(0).click()
    await expect(page).toHaveURL(`/nginx-sites/${site.id}`)
  })

  test('失敗通知明細：沿用首頁的狀態與起迄，超過 100 筆可繼續載入，可改看全部', async ({ page }) => {
    await mockHome(page, { ...FULL, notifications: { ...NOTIFY, failed: 101 } })
    const queries: Record<string, string>[] = []
    const row = (i: number) => ({ id: 9800 + i, event_type: 'test', title: `HD-失敗 ${i}`, body: '內容', created_at: '2026-12-03T02:00:00Z', sent_at: null, status: 'failed', retries: 5, last_error: '逾時' })
    await page.route(
      (url) => url.pathname === '/api/notifications/log',
      (route) => {
        const query = Object.fromEntries(new URL(route.request().url()).searchParams)
        queries.push(query)
        const offset = Number(query.offset ?? 0)
        if (query.status !== 'failed') return route.fulfill({ json: [row(500)] })
        // 第二頁重複帶回第一頁最後一筆，模擬讀取期間有新紀錄插入
        return route.fulfill({ json: offset ? [row(99), row(100)] : Array.from({ length: 100 }, (_, i) => row(i)) })
      },
    )
    await page.goto('/')
    await page.getByTestId('ops-notifications').getByRole('link', { name: '失敗 101 筆' }).click()
    const log = page.getByTestId('notification-log')
    await expect(log.getByRole('listitem')).toHaveCount(100)
    expect(queries[0]).toEqual({ limit: '100', offset: '0', status: 'failed', since: NOTIFY.since, until: NOTIFY.until })
    const filter = page.getByTestId('log-filter')
    await expect(filter).toContainText('失敗')
    await expect(filter).toContainText('2026/12/04')
    await expect(filter).toBeInViewport()

    await page.getByRole('button', { name: '載入更多' }).click()
    await expect(log.getByRole('listitem')).toHaveCount(101)
    expect(queries[1]).toEqual({ ...queries[0], offset: '100' })
    await expect(page.getByRole('button', { name: '載入更多' })).toHaveCount(0)

    await filter.getByRole('link', { name: '顯示全部紀錄' }).click()
    await expect(page).toHaveURL('/notifications')
    await expect(log.getByRole('listitem')).toHaveCount(1)
    await expect(filter).toHaveCount(0)

    // 離開頁面時網址條件也會改變，但不應再讀取紀錄
    const sent = queries.length
    await page.goBack()
    await expect(log.getByRole('listitem')).toHaveCount(100)
    expect(queries.length).toBe(sent + 1)
    await page.goBack()
    // 維運狀態在首頁最後才讀取，出現時若有多餘的紀錄請求也早已送出
    await expect(page.getByTestId('ops-scan')).toContainText('找到 12 台')
    expect(queries.length).toBe(sent + 1)
  })

  test('在篩選中的紀錄頁發送測試通知：改看全部，才看得到剛發送的那筆', async ({ page }) => {
    const query = { id: 9900, event_type: 'test', title: 'HD-測試通知', body: '內容', created_at: '2026-12-04T03:00:00Z', sent_at: null, status: 'failed', retries: 0, last_error: '逾時' }
    await page.route('**/api/notifications/test', (route) => route.fulfill({ json: query }))
    await page.route(
      (url) => url.pathname === '/api/notifications/log',
      (route) => route.fulfill({ json: new URL(route.request().url()).searchParams.has('until') ? [] : [query] }),
    )
    await page.goto(`/notifications?status=failed&since=${NOTIFY.since}&until=${NOTIFY.until}`)
    await expect(page.getByText('沒有符合條件的通知')).toBeVisible()
    await page.getByTestId('send-test').click()
    await expect(page).toHaveURL('/notifications')
    await expect(page.getByTestId('notification-log')).toContainText('HD-測試通知')
  })

  test('通知設定讀取失敗：可重試，且不影響定位到紀錄', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 420 })
    let fail = true
    await page.route('**/api/notifications/settings', (route) => (fail ? route.fulfill(boom('設定讀取失敗')) : route.continue()))
    const row = (i: number) => ({ id: 9800 + i, event_type: 'test', title: `HD-失敗 ${i}`, body: '內容', created_at: '2026-12-03T02:00:00Z', sent_at: null, status: 'failed', retries: 5, last_error: '逾時' })
    await page.route(
      (url) => url.pathname === '/api/notifications/log',
      (route) => route.fulfill({ json: Array.from({ length: 20 }, (_, i) => row(i)) }),
    )
    await page.goto(`/notifications?status=failed&since=${NOTIFY.since}&until=${NOTIFY.until}`)
    const error = page.getByRole('alert').filter({ hasText: '設定讀取失敗' })
    await expect(error).toBeAttached()
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0)
    fail = false
    await error.getByRole('button', { name: '重試' }).click()
    await expect(page.getByRole('heading', { name: '靜音時段' })).toBeAttached()
  })

  test('摘要讀完前就離開首頁：不再送出維運與活動的請求', async ({ page }) => {
    const { counts } = await mockHome(page, { ...FULL, summary: undefined })
    let release = () => {}
    const gate = new Promise<void>((resolve) => (release = resolve))
    await page.route('**/api/home/devices', async (route) => {
      await gate
      await route.fulfill({ json: FULL.summary })
    })
    await page.goto('/')
    await expect(page.getByTestId('home-networks')).toContainText('127／254')
    await page.getByRole('link', { name: '到期項目', exact: true }).click()
    await expect(page.getByRole('heading', { name: '到期項目', level: 1 })).toBeVisible()
    const answered = page.waitForResponse('**/api/home/devices')
    release()
    await answered
    // 再送一個請求當作時間標記：它完成時，首頁若有後續請求也已送出
    await page.evaluate(() => fetch('/api/health').then((r) => r.text()))
    for (const key of ['scan', 'notifications', 'reviews', 'activity']) expect(counts[key]).toBeUndefined()
  })

  test('通知明細讀取失敗：顯示錯誤而非沒有紀錄，重試後恢復', async ({ page }) => {
    let fail = true
    await page.route(
      (url) => url.pathname === '/api/notifications/log',
      (route) => (fail ? route.fulfill(boom('紀錄讀取失敗')) : route.fulfill({ json: [] })),
    )
    await page.goto(`/notifications?status=failed&since=${NOTIFY.since}&until=${NOTIFY.until}`)
    const section = page.getByRole('region', { name: '發送紀錄' })
    await expect(section.getByRole('alert')).toContainText('紀錄讀取失敗')
    await expect(section).not.toContainText('沒有符合')
    fail = false
    await section.getByRole('button', { name: '重試' }).click()
    await expect(section).toContainText('沒有符合條件的通知')
  })

  test('位址核對入口：等上方內容載入後定位到核對區；讀取失敗可重試，沒有差異時說明', async ({ page }) => {
    const issue = {
      kind: 'route', record_id: 9901, field: 'url', value: 'http://192.168.50.21:80/', ip: '192.168.50.21', device: { id: 9001, name: 'HD-在線' },
      candidates: [{ ip: '192.168.50.22', value: 'http://192.168.50.22:80/' }], held: false, context: 'http://192.168.50.21:80/', scope: 'internal',
    }
    // 上方的待確認清單較晚回應且很長，太早捲動會被推離畫面
    const review = (i: number) => ({ id: 9950 + i, source: 'service', reason: 'missing_url', original: { name: `HD-舊入口 ${i}` }, service: null, tunnel: null, nginx_site: null })
    await page.route('**/api/access-reviews', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 400))
      await route.fulfill({ json: Array.from({ length: 30 }, (_, i) => review(i)) })
    })
    let respond: (route: Route) => Promise<void> = (route) => route.fulfill({ json: [issue] })
    await page.route(
      (url) => url.pathname === '/api/address-reviews',
      (route) => respond(route),
    )
    await mockHome(page, FULL)
    await page.goto('/')
    await page.getByTestId('ops-reviews').getByRole('link').click()
    await expect(page).toHaveURL('/access#address-review')
    await expect(page.getByTestId('review-list')).toBeAttached()
    const heading = page.getByRole('heading', { name: /IP 位址核對/ })
    await expect(heading).toBeInViewport()
    await expect(heading).toBeFocused()

    // 載入較慢而使用者已開始操作時，不搶走焦點
    await page.reload()
    const search = page.getByRole('textbox', { name: '搜尋存取網址' })
    await search.focus()
    await expect(page.getByTestId('review-list')).toBeAttached()
    await expect(heading).toBeAttached()
    await page.evaluate(() => new Promise(requestAnimationFrame))
    await expect(search).toBeFocused()

    respond = (route) => route.fulfill(boom('核對讀取失敗'))
    await page.reload()
    const panel = page.getByTestId('address-review')
    await expect(panel.getByRole('alert')).toContainText('核對讀取失敗')
    await expect(panel).not.toContainText('沒有待核對')
    respond = (route) => route.fulfill({ json: [] })
    await panel.getByRole('button', { name: '重試' }).click()
    await expect(panel).toContainText('目前沒有待核對的位址')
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
    for (const id of ['home-operations', 'home-activity']) await expect(page.getByTestId(id)).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  })
})
