import { expect, test, type Locator, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 服務多筆連接埠與目標埠。「埠主機」（192.168.50.71）跑 AdGuard Home（本檔以畫面建立）與「埠應用」：
// 管理 8080、API 8000（皆 TCP／HTTP）。「埠代理」上有站台 ports.example.com，Tunnel「埠通道」部署在埠代理。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const devices = (await (await page.request.get('/api/devices?q=埠')).json()) as { id: number; name: string }[]
  const found = (name: string) => devices.find((d) => d.name === name)?.id
  if (found('埠主機')) {
    ids.host = found('埠主機')!
    ids.proxy = found('埠代理')!
    const services = (await (await page.request.get('/api/services?q=埠應用')).json()) as { id: number }[]
    ids.app = services[0].id
    ids.site = ((await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string }[]).find((s) => s.server_name === 'ports.example.com')!.id
    await page.close()
    return
  }
  const vm = await typeId(page, '虛擬機')
  ids.host = (await apiPost(page, '/api/devices', { name: '埠主機', type_id: vm })).id
  const nic = await apiPost(page, `/api/devices/${ids.host}/interfaces`, { mac: '00:11:32:00:36:01' })
  await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip: '192.168.50.71' })
  ids.proxy = (await apiPost(page, '/api/devices', { name: '埠代理', type_id: vm })).id
  ids.app = (
    await apiPost(page, '/api/services', {
      name: '埠應用',
      host_device_id: ids.host,
      ports: [
        { purpose: '管理', host_port: 8080, transport: 'tcp', app_protocol: 'http' },
        { purpose: 'API', host_port: 8000, transport: 'tcp', app_protocol: 'http' },
      ],
    })
  ).id
  ids.site = (await apiPost(page, '/api/nginx-sites', { host_device_id: ids.proxy, server_name: 'ports.example.com' })).id
  await apiPost(page, '/api/tunnels', { name: '埠通道', connectors: [{ device_id: ids.proxy }] })
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// 填一列連接埠；傳輸與應用協定是該列的第一、第二個下拉選單
async function fillPort(page: Page, row: Locator, i: number, port: { purpose: string; host: string; container?: string; transport: string; protocol: string }) {
  await row.getByRole('textbox', { name: `第 ${i} 筆用途` }).fill(port.purpose)
  await row.getByRole('textbox', { name: `第 ${i} 筆主機 Port` }).fill(port.host)
  if (port.container) await row.getByRole('textbox', { name: `第 ${i} 筆容器 Port` }).fill(port.container)
  await pick(page, row.locator('.n-base-selection').nth(0), port.transport)
  await pick(page, row.locator('.n-base-selection').nth(1), port.protocol)
}

test('AdGuard Home 三個埠可保存，重新開啟編輯仍是三筆', async ({ page }) => {
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  await page.fill('input[name=service-name]', 'AdGuard Home')
  await pick(page, page.getByTestId('service-host').locator('.n-base-selection'), '埠主機（虛擬機）')
  const rows = dialog(page).getByTestId('port-row')
  const ports = [
    { purpose: '管理介面', host: '3300', container: '3000', transport: 'TCP', protocol: 'HTTP' },
    { purpose: 'DNS', host: '53', transport: 'TCP', protocol: 'DNS' },
    { purpose: 'DNS', host: '53', transport: 'UDP', protocol: 'DNS' },
  ]
  for (const [i, port] of ports.entries()) {
    await dialog(page).getByRole('button', { name: '新增連接埠' }).click()
    await fillPort(page, rows.nth(i), i + 1, port)
  }
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(page.getByRole('heading', { name: 'AdGuard Home' })).toBeVisible()
  const list = page.getByTestId('service-ports')
  await expect(list.locator('li')).toHaveCount(3)
  await expect(list).toContainText('3300→3000/TCP')
  await expect(list).toContainText('53/UDP')
  // 只有 HTTP 3300 產生內網建議
  await expect(page.getByTestId('internal-suggestion').getByRole('radio')).toHaveCount(1)
  await expect(page.getByTestId('suggestion-preview')).toHaveText('http://192.168.50.71:3300/')

  // 重開編輯：三筆都在；再加一筆同傳輸協定的 53 會被拒絕並標在該列
  await page.getByRole('button', { name: '編輯' }).click()
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(0).getByRole('textbox', { name: '第 1 筆容器 Port' })).toHaveValue('3000')
  await expect(rows.nth(2)).toContainText('UDP')
  await dialog(page).getByRole('button', { name: '新增連接埠' }).click()
  await rows.nth(3).getByRole('textbox', { name: '第 4 筆主機 Port' }).fill('53')
  await pick(page, rows.nth(3).locator('.n-base-selection').nth(0), 'UDP')
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(rows.nth(3)).toContainText('已有相同傳輸協定的主機埠')
  await rows.nth(3).getByRole('button', { name: '移除第 4 筆連接埠' }).click()
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(list.locator('li')).toHaveCount(3)

  // 清單與設備頁都列出全部埠
  await page.goto('/services')
  await page.getByRole('textbox', { name: '搜尋服務' }).fill('AdGuard')
  await expect(page.getByTestId('service-list').locator('> li')).toHaveCount(1)
  await expect(page.getByTestId('service-port')).toContainText('管理介面 3300→3000/TCP、DNS 53/TCP、DNS 53/UDP')
  await page.goto(`/devices/${ids.host}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-services')).toContainText('管理介面 3300→3000/TCP')
})

test('外網 HTTPS 443 經 Tunnel 到服務的 8080，兩個埠各自保留', async ({ page }) => {
  await page.goto(`/services/${ids.app}`)
  await page.getByRole('button', { name: '新增存取網址' }).click()
  await page.fill('input[name=access-url]', 'https://ports.example.com/')
  await dialog(page).getByText('外網', { exact: true }).click()
  await dialog(page).getByText('Tunnel', { exact: true }).click()
  await pick(page, page.getByTestId('route-tunnel').locator('.n-base-selection'), '埠通道')
  await page.fill('input[name=route-internal-address]', 'http://192.168.50.71:8080')
  await expect(page.getByTestId('route-service')).toContainText('埠應用')
  await pick(page, page.getByTestId('route-service-port').locator('.n-base-selection'), '管理 8080/TCP')
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()
  await expect(dialog(page)).toHaveCount(0)
  const urls = page.getByTestId('service-urls')
  await expect(urls).toContainText('https://ports.example.com/')
  await expect(urls).toContainText('目標 管理 8080/TCP')
  const endpoints = (await (await page.request.get('/api/access-endpoints?q=ports.example.com')).json()) as { port: number; routes: { service_port: { host_port: number } }[] }[]
  expect(endpoints[0].port).toBe(443)
  expect(endpoints[0].routes[0].service_port.host_port).toBe(8080)
})

test('Location 選 API 埠只建議該埠的位址，未採用前保留手填值；改綁服務會清掉埠', async ({ page }) => {
  await page.goto(`/nginx-sites/${ids.site}`)
  await page.getByRole('button', { name: '新增規則' }).click()
  await page.fill('input[name=location-path]', '/api/')
  await page.fill('input[name=location-upstream]', 'http://app:8000')
  await pick(page, page.getByTestId('location-service').locator('.n-base-selection'), '埠應用（埠主機）')
  const suggest = page.getByTestId('upstream-suggestion')
  await expect(suggest.getByRole('button')).toHaveCount(2)
  await pick(page, page.getByTestId('location-service-port').locator('.n-base-selection'), 'API 8000/TCP')
  await expect(suggest.getByRole('button')).toHaveText(['採用 http://192.168.50.71:8000'])
  await expect(page.locator('input[name=location-upstream]')).toHaveValue('http://app:8000')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page.getByText('API 8000/TCP')).toBeVisible()

  // 重開後埠仍選著；改綁其他服務時清掉
  await page.getByRole('button', { name: '編輯規則 /api/' }).click()
  await expect(page.getByTestId('location-service-port')).toContainText('API 8000/TCP')
  await pick(page, page.getByTestId('location-service').locator('.n-base-selection'), 'AdGuard Home（埠主機）')
  await expect(page.getByTestId('location-service-port')).not.toContainText('API')
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）服務明細與連接埠編輯不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    const [service] = (await (await page.request.get('/api/services?q=AdGuard')).json()) as { id: number }[]
    await page.goto(`/services/${service.id}`)
    await expect(page.getByTestId('service-ports').locator('li')).toHaveCount(3)
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/service-ports-detail-${width}-${theme}.png`, fullPage: true })
    await page.getByRole('button', { name: '編輯' }).click()
    const card = dialog(page)
    await expect(dialog(page).getByTestId('port-row')).toHaveCount(3)
    expect(await overflow()).toBe(0)
    expect(await card.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/service-ports-dialog-${width}-${theme}.png` })
  })
}
