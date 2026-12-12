import { expect, test, type Page } from '@playwright/test'
import { login, pick } from './helpers'

// IP 總覽：狀態捷徑、搜尋、精確定位、全網段摘要與可收合分區統計。
// 四類狀態與跨分區情境以攔截 API 的固定網段 10.9.0.0/24 驗證；配置流程回歸使用真實資料（家用內網）。
const NET = 9501
const OTHER_NET = 9502
const ZONES = [
  { id: 9601, name: 'A 區', start_ip: '10.9.0.2', end_ip: '10.9.0.49', range_label: '.2–.49', type_ids: [] },
  { id: 9602, name: 'B 區', start_ip: '10.9.0.50', end_ip: '10.9.0.99', range_label: '.50–.99', type_ids: [] },
]

function zoneOf(last: number) {
  if (last >= 2 && last <= 49) return ZONES[0]
  if (last >= 50 && last <= 99) return ZONES[1]
  return null
}

// .2 已配置 IPX-NAS、.21 異常 IPX-相機、.60 未登記佔用、.120 已配置 ipx-Printer（不屬分區），其餘可用
const SPECIAL: Record<number, { status: string; device_id?: number; device_name?: string; discovered_id?: number }> = {
  2: { status: 'assigned', device_id: 9701, device_name: 'IPX-NAS' },
  21: { status: 'anomaly', device_id: 9702, device_name: 'IPX-相機' },
  60: { status: 'unregistered', discovered_id: 9801 },
  120: { status: 'assigned', device_id: 9703, device_name: 'ipx-Printer' },
}
const ADDRESSES = Array.from({ length: 254 }, (_, i) => {
  const last = i + 1
  const zone = zoneOf(last)
  const special = SPECIAL[last] ?? { status: 'free' }
  return { ip: `10.9.0.${last}`, zone_id: zone?.id ?? null, zone_name: zone?.name ?? null, interface_id: null, note: null, device_id: null, device_name: null, discovered_id: null, ...special }
})
const zoneStat = (z: (typeof ZONES)[number] | null, name: string, label: string | null) => {
  const list = ADDRESSES.filter((a) => a.zone_id === (z?.id ?? null))
  const assigned = list.filter((a) => a.status !== 'free').length
  return { zone_id: z?.id ?? null, name, range_label: label, total: list.length, assigned, available: list.length - assigned }
}
const OVERVIEW = {
  network_id: NET,
  name: 'IPX 測試網段',
  cidr: '10.9.0.0/24',
  addresses: ADDRESSES,
  zones: [zoneStat(ZONES[0], 'A 區', '.2–.49'), zoneStat(ZONES[1], 'B 區', '.50–.99'), zoneStat(null, '不屬任何分區', null)],
}
const NETWORKS = [
  { id: NET, name: 'IPX 測試網段', cidr: '10.9.0.0/24', notes: null, zones: ZONES, assignment_count: 3 },
  { id: OTHER_NET, name: 'IPX 另一網段', cidr: '10.8.0.0/30', notes: null, zones: [], assignment_count: 0 },
]
const OTHER_OVERVIEW = {
  network_id: OTHER_NET,
  name: 'IPX 另一網段',
  cidr: '10.8.0.0/30',
  addresses: [1, 2].map((n) => ({ ip: `10.8.0.${n}`, zone_id: null, zone_name: null, status: 'free', device_id: null, device_name: null, interface_id: null, discovered_id: null, note: null })),
  zones: [{ zone_id: null, name: '不屬任何分區', range_label: null, total: 2, assigned: 0, available: 2 }],
}

async function mockIp(page: Page) {
  await page.route('**/api/networks', (r) => (r.request().method() === 'GET' ? r.fulfill({ json: NETWORKS }) : r.continue()))
  await page.route(`**/api/networks/${NET}/overview`, (r) => r.fulfill({ json: OVERVIEW }))
  await page.route(`**/api/networks/${OTHER_NET}/overview`, (r) => r.fulfill({ json: OTHER_OVERVIEW }))
}

function shortcut(page: Page, name: string) {
  return page.getByRole('group', { name: '狀態捷徑' }).getByRole('button', { name, exact: true })
}

// 目前檢視（格狀或清單）中所有位址的 IP
async function shownIps(page: Page): Promise<string[]> {
  const grid = page.getByTestId('ip-grid')
  const scope = (await grid.count()) ? grid : page.getByTestId('ip-list')
  return scope.locator('[data-ip]').evaluateAll((els) => els.map((e) => e.getAttribute('data-ip')!))
}

function search(page: Page) {
  return page.getByRole('textbox', { name: '搜尋 IP 或設備' })
}

test.beforeEach(({ page }) => login(page))

test.describe('狀態捷徑與搜尋', () => {
  test('分區內「已使用」含所有非可用狀態，兩種檢視一致；名稱不分大小寫、IP 部分比對', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await pick(page, page.getByTestId('zone-filter').locator('.n-base-selection'), 'A 區（.2–.49）')
    await shortcut(page, '已使用').click()
    await expect(shortcut(page, '已使用')).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByTestId('status-filter')).toContainText('已使用')
    expect(await shownIps(page)).toEqual(['10.9.0.2', '10.9.0.21'])
    await page.getByText('清單', { exact: true }).click()
    expect(await shownIps(page)).toEqual(['10.9.0.2', '10.9.0.21'])

    await search(page).fill('  ipx-nas ')
    expect(await shownIps(page)).toEqual(['10.9.0.2'])
    await search(page).fill('10.9.0.2')
    expect(await shownIps(page)).toEqual(['10.9.0.2', '10.9.0.21'])
    await page.getByText('格狀', { exact: true }).click()
    expect(await shownIps(page)).toEqual(['10.9.0.2', '10.9.0.21'])
    await expect(search(page)).toHaveValue('10.9.0.2')

    // 不屬分區的 ipx-Printer 以名稱大寫搜尋也找得到（先清分區）
    await page.getByTestId('zone-filter').locator('.n-base-selection').hover()
    await page.getByTestId('zone-filter').locator('.n-base-clear').click()
    await search(page).fill('IPX-PRINTER')
    expect(await shownIps(page)).toEqual(['10.9.0.120'])
  })

  test('查無結果顯示提示，清除搜尋還原原條件，仍可從可用位址開始配置', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await shortcut(page, '可用').click()
    await search(page).fill('沒有這台')
    await expect(page.getByTestId('ip-empty')).toContainText('沒有符合條件的位址')
    await search(page).fill('')
    await expect(page.getByTestId('ip-empty')).toHaveCount(0)
    const ips = await shownIps(page)
    expect(ips).toHaveLength(250)
    await expect(shortcut(page, '可用')).toHaveAttribute('aria-pressed', 'true')
    await page.locator('[data-ip="10.9.0.3"]').click()
    await expect(page.getByRole('dialog')).toContainText('配置 10.9.0.3')
  })

  test('切換網段清空分區、狀態與搜尋', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await pick(page, page.getByTestId('zone-filter').locator('.n-base-selection'), 'A 區（.2–.49）')
    await shortcut(page, '異常').click()
    await search(page).fill('IPX')
    await pick(page, page.getByTestId('network-filter').locator('.n-base-selection'), 'IPX 另一網段（10.8.0.0/30）')
    await expect(search(page)).toHaveValue('')
    await expect(shortcut(page, '全部')).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByTestId('zone-filter')).toContainText('全部分區')
    expect(await shownIps(page)).toEqual(['10.8.0.1', '10.8.0.2'])
  })
})

test.describe('精確定位', () => {
  test('定位 .2 不誤選 .20：捲動、聚焦並標示，不開啟配置；Enter 也可定位', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await search(page).fill('10.9.0.2')
    await page.getByRole('button', { name: '定位' }).click()
    const target = page.locator('[data-ip="10.9.0.2"]')
    await expect(target).toBeFocused()
    await expect(target).toHaveClass(/located/)
    await expect(target).toBeInViewport()
    await expect(page.locator('[data-ip="10.9.0.20"]')).not.toHaveClass(/located/)
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page).toHaveURL(new RegExp(`/ip-overview\\?network=${NET}`))

    await search(page).fill('10.9.0.200')
    await search(page).press('Enter')
    await expect(page.locator('[data-ip="10.9.0.200"]')).toBeFocused()
    // 只標示新的定位位址（.2 已不在搜尋結果中）
    await expect(page.locator('.located')).toHaveCount(1)
    await expect(page.locator('.located')).toHaveAttribute('data-ip', '10.9.0.200')

    // 清除搜尋即取消標示
    await search(page).fill('')
    await expect(page.locator('.located')).toHaveCount(0)
  })

  test('格式錯誤、不在網段、被篩選排除各有不同提示，保留目前檢視', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    const hint = page.getByTestId('locate-hint')
    await search(page).fill('10.9.0')
    await search(page).press('Enter')
    await expect(hint).toContainText('完整的 IPv4')
    await search(page).fill('10.9.1.5')
    await search(page).press('Enter')
    await expect(hint).toContainText('不在')
    await expect(hint).toContainText('10.9.0.0/24')
    await shortcut(page, '可用').click()
    await search(page).fill('10.9.0.2')
    await search(page).press('Enter')
    await expect(hint).toContainText('篩選')
    await expect(shortcut(page, '可用')).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('.located')).toHaveCount(0)
  })

  test('「可用」下定位已配置位址被提示，切回「全部」後提示消失、不搶焦點，再定位才聚焦', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    const hint = page.getByTestId('locate-hint')
    await shortcut(page, '可用').click()
    await search(page).fill('10.9.0.2')
    await search(page).press('Enter')
    await expect(hint).toContainText('篩選')

    await shortcut(page, '全部').click()
    await expect(page.locator('[data-ip="10.9.0.2"]')).toBeVisible()
    await expect(hint).toHaveCount(0)
    await expect(search(page)).toHaveValue('10.9.0.2')
    await expect(shortcut(page, '全部')).toBeFocused()
    await expect(page.locator('.located')).toHaveCount(0)

    await search(page).press('Enter')
    await expect(page.locator('[data-ip="10.9.0.2"]')).toBeFocused()
    await expect(page.locator('[data-ip="10.9.0.2"]')).toHaveClass(/located/)
  })

  test('格狀檢視被分區與狀態同時排除：依次解除，仍被排除時保留提示，可見時提示消失', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await expect(page.getByTestId('ip-grid')).toBeVisible()
    const hint = page.getByTestId('locate-hint')
    await pick(page, page.getByTestId('zone-filter').locator('.n-base-selection'), 'B 區（.50–.99）')
    await shortcut(page, '已配置').click()
    await search(page).fill('10.9.0.3')
    await search(page).press('Enter')
    await expect(hint).toContainText('篩選')

    // 先解除分區：狀態仍排除 .3（可用），提示保留
    await page.getByTestId('zone-filter').locator('.n-base-selection').hover()
    await page.getByTestId('zone-filter').locator('.n-base-clear').click()
    await expect(page.getByTestId('zone-filter')).toContainText('全部分區')
    await expect(hint).toContainText('篩選')
    // 再解除狀態：位址可見，提示消失，未開啟配置也未離開
    await shortcut(page, '全部').click()
    await expect(page.locator('[data-ip="10.9.0.3"]')).toBeVisible()
    await expect(hint).toHaveCount(0)
    await expect(page.locator('[data-ip="10.9.0.3"]')).not.toBeFocused()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page).toHaveURL(/\/ip-overview\?/)
    await expect(page.getByTestId('ip-grid')).toBeVisible()
    await expect(search(page)).toHaveValue('10.9.0.3')
  })

  test('格式與網段錯誤不因調整篩選消失；已定位目標被篩掉再切回不會恢復標示', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    const hint = page.getByTestId('locate-hint')
    await search(page).fill('10.9.0')
    await search(page).press('Enter')
    await expect(hint).toContainText('完整的 IPv4')
    await shortcut(page, '可用').click()
    await expect(hint).toContainText('完整的 IPv4')
    await search(page).fill('10.9.1.5')
    await search(page).press('Enter')
    await expect(hint).toContainText('不在')
    await shortcut(page, '全部').click()
    await expect(hint).toContainText('不在')

    await search(page).fill('10.9.0.2')
    await search(page).press('Enter')
    await expect(page.locator('[data-ip="10.9.0.2"]')).toHaveClass(/located/)
    await pick(page, page.getByTestId('zone-filter').locator('.n-base-selection'), 'B 區（.50–.99）')
    await expect(page.locator('[data-ip="10.9.0.2"]')).toHaveCount(0)
    await pick(page, page.getByTestId('zone-filter').locator('.n-base-selection'), 'A 區（.2–.49）')
    await expect(page.locator('[data-ip="10.9.0.2"]')).toBeVisible()
    await expect(page.locator('.located')).toHaveCount(0)
    await expect(hint).toHaveCount(0)
  })
})

test.describe('網段摘要與分區統計', () => {
  test('全網段四類數量合計等於主機數；分區統計可收合，含不屬任何分區', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    const summary = page.getByTestId('ip-summary')
    await expect(summary).toContainText('主機 254')
    await expect(summary.getByTestId('count-assigned')).toHaveText('2')
    await expect(summary.getByTestId('count-anomaly')).toHaveText('1')
    await expect(summary.getByTestId('count-unregistered')).toHaveText('1')
    await expect(summary.getByTestId('count-free')).toHaveText('250')

    const toggle = page.getByRole('button', { name: /分區統計/ })
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expect(page.getByTestId('zone-stat-不屬任何分區')).toBeVisible()
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await expect(page.getByTestId('zone-stat-A 區')).toBeHidden()
    expect(await shownIps(page)).toHaveLength(254)
  })

  test('手機預設清單、統計收合；從分區連結進入時篩選有效，摘要仍是整個網段', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 })
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}&zone=${ZONES[1].id}`)
    await expect(page.getByTestId('ip-list')).toBeVisible()
    await expect(page.getByTestId('zone-filter')).toContainText('B 區')
    await expect(page.getByTestId('ip-summary')).toContainText('主機 254')
    const toggle = page.getByRole('button', { name: /分區統計/ })
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(page.getByTestId('zone-stat-不屬任何分區')).toBeVisible()
    expect(await shownIps(page)).toHaveLength(50)
    await toggle.click()
    expect(await shownIps(page)).toHaveLength(50)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  })

  test('首頁網段連結與網段配置圖的分區連結都進入正確的網段與分區', async ({ page }) => {
    const networks = (await (await page.request.get('/api/networks')).json()) as { id: number; zones: { id: number; name: string }[] }[]
    const net = networks.find((n) => n.zones.length)!
    await page.goto('/graphs/zones')
    await page.getByTestId('zone-bars').getByRole('link', { name: new RegExp(net.zones[0].name) }).first().click()
    await expect(page).toHaveURL(new RegExp(`network=${net.id}.*zone=${net.zones[0].id}`))
    await expect(page.getByTestId('zone-filter')).toContainText(net.zones[0].name)
    await page.goto('/')
    await page.getByTestId('home-networks').locator(`a[href="/ip-overview?network=${net.id}"]`).click()
    await expect(page).toHaveURL(new RegExp(`network=${net.id}`))
  })
})

test.describe('位址操作回歸', () => {
  test('異常、已配置前往設備，未登記前往待確認', async ({ page }) => {
    await mockIp(page)
    await page.goto(`/ip-overview?network=${NET}`)
    await page.locator('[data-ip="10.9.0.21"]').click()
    await expect(page).toHaveURL('/devices/9702')
    await page.goto(`/ip-overview?network=${NET}`)
    await page.locator('[data-ip="10.9.0.60"]').click()
    await expect(page).toHaveURL('/discovered')
  })

  test('從可用位址配置後，結果、摘要與分區統計同步更新（真實資料）', async ({ page }) => {
    const networks = (await (await page.request.get('/api/networks')).json()) as { id: number; cidr: string }[]
    const net = networks.find((n) => n.cidr === '192.168.50.0/24')!
    await page.goto(`/ip-overview?network=${net.id}`)
    const summary = page.getByTestId('ip-summary')
    const before = Number(await summary.getByTestId('count-assigned').innerText())
    const freeBefore = Number(await summary.getByTestId('count-free').innerText())
    await page.getByText('清單', { exact: true }).click()
    await shortcut(page, '可用').click()
    await search(page).fill('192.168.50.53')
    await search(page).press('Enter')
    await page.locator('[data-ip="192.168.50.53"]').click()
    await pick(page, page.getByTestId('assign-device').locator('.n-base-selection'), 'NAS-2（NAS）')
    await page.getByTestId('assign-interface').click()
    await page.locator('.n-base-select-option', { hasText: '新增一張網卡' }).click()
    await page.getByRole('button', { name: '配置 IP' }).click()
    await expect(page.locator('.n-message', { hasText: '已配置 192.168.50.53' })).toBeVisible()
    await expect(summary.getByTestId('count-assigned')).toHaveText(String(before + 1))
    await expect(summary.getByTestId('count-free')).toHaveText(String(freeBefore - 1))
    // 仍在「可用」條件下，剛配置的位址從結果消失
    await expect(page.locator('[data-ip="192.168.50.53"]')).toHaveCount(0)
    await shortcut(page, '已配置').click()
    await search(page).fill('192.168.50.53')
    await expect(page.locator('[data-ip="192.168.50.53"]')).toContainText('NAS-2')
  })
})
