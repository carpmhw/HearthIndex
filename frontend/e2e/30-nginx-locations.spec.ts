import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// Nginx 站台的 Location 規則：多 IP 位址建議、手填值保留、各規則獨立增修刪。
// 「規則主機」有兩個 IP，跑「規則前端」（3000）與「規則後端」（8000）；站台 rules.example.com 在「規則 Nginx」上。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重啟並重跑 beforeAll；已建立的資料沿用，避免 MAC、名稱重複
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const find = async (path: string, name: string, key = 'name') =>
    ((await (await page.request.get(`${path}?q=${encodeURIComponent(name)}`)).json()) as Record<string, unknown>[]).find((x) => x[key] === name) as
      | { id: number }
      | undefined
  let vm = await find('/api/devices', '規則主機')
  if (!vm) {
    vm = await apiPost(page, '/api/devices', { name: '規則主機', type_id: await typeId(page, '虛擬機') })
    for (const [mac, ip] of [
      ['00:11:32:00:30:01', '192.168.50.81'],
      ['00:11:32:00:30:02', '192.168.50.82'],
    ]) {
      const nic = await apiPost(page, `/api/devices/${vm.id}/interfaces`, { mac })
      await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip })
    }
  }
  const nginx = (await find('/api/devices', '規則 Nginx')) ?? (await apiPost(page, '/api/devices', { name: '規則 Nginx', type_id: await typeId(page, 'NAS') }))
  ids.web = ((await find('/api/services', '規則前端')) ?? (await apiPost(page, '/api/services', { name: '規則前端', host_device_id: vm.id, ports: [{ host_port: 3000, transport: 'tcp', app_protocol: 'http' }] }))).id
  ids.api = ((await find('/api/services', '規則後端')) ?? (await apiPost(page, '/api/services', { name: '規則後端', host_device_id: vm.id, ports: [{ host_port: 8000, transport: 'tcp', app_protocol: 'http' }] }))).id
  const sites = (await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string }[]
  ids.site = (sites.find((s) => s.server_name === 'rules.example.com') ?? (await apiPost(page, '/api/nginx-sites', { host_device_id: nginx.id, server_name: 'rules.example.com', listen_port: 80 }))).id
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function rules(page: Page) {
  return page.getByTestId('location-list').locator('> li')
}

function dialog(page: Page) {
  return page.locator('.n-card').filter({ hasText: 'Location 規則' }).last()
}

async function openNew(page: Page) {
  await page.getByRole('button', { name: '新增規則' }).click()
  await expect(page.locator('input[name=location-path]')).toBeVisible()
}

test('選服務列出每個主機 IP 的建議，手填位址不被覆蓋，採用後才更新', async ({ page }) => {
  await page.goto(`/nginx-sites/${ids.site}`)
  await openNew(page)
  const upstream = page.locator('input[name=location-upstream]')
  await upstream.fill('http://frontend:3000')
  await pick(page, page.getByTestId('location-service').locator('.n-base-selection'), '規則前端（規則主機）')
  const suggestion = page.getByTestId('upstream-suggestion')
  await expect(suggestion.getByRole('button')).toHaveText(['採用 http://192.168.50.81:3000', '採用 http://192.168.50.82:3000'])
  await expect(upstream).toHaveValue('http://frontend:3000')

  await suggestion.getByRole('button', { name: '採用 http://192.168.50.82:3000' }).click()
  await expect(upstream).toHaveValue('http://192.168.50.82:3000')
  // 已採用的候選不再列出
  await expect(suggestion.getByRole('button')).toHaveText(['採用 http://192.168.50.81:3000'])
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(rules(page)).toHaveCount(1)
  await expect(rules(page).first()).toContainText('/')
  await expect(rules(page).first()).toContainText('規則前端')
  await expect(rules(page).first()).toContainText('http://192.168.50.82:3000')

  // 編輯時保留既有位址，換服務也不覆寫
  await page.getByRole('button', { name: '編輯規則 /', exact: true }).click()
  await expect(upstream).toHaveValue('http://192.168.50.82:3000')
  await pick(page, page.getByTestId('location-service').locator('.n-base-selection'), '規則後端（規則主機）')
  await expect(page.getByTestId('upstream-suggestion').getByRole('button').first()).toHaveText('採用 http://192.168.50.81:8000')
  await expect(upstream).toHaveValue('http://192.168.50.82:3000')
  await page.getByRole('button', { name: '取消' }).click()
})

test('多條規則可各自新增、編輯與刪除，錯誤標在欄位上', async ({ page }) => {
  await page.goto(`/nginx-sites/${ids.site}`)
  await expect(rules(page)).toHaveCount(1)

  await openNew(page)
  await page.locator('input[name=location-path]').fill('/api/')
  await pick(page, page.getByTestId('location-service').locator('.n-base-selection'), '規則後端（規則主機）')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(rules(page)).toHaveCount(2)

  await openNew(page)
  await page.locator('input[name=location-path]').fill('/ws/')
  await page.locator('input[name=location-upstream]').fill('http://socket:9000')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(rules(page)).toHaveCount(3)
  await expect(rules(page).filter({ hasText: '/ws/' })).toContainText('未指定')

  // 重複路徑：409 標在路徑欄
  await openNew(page)
  await page.locator('input[name=location-path]').fill('/api/')
  await page.locator('input[name=location-upstream]').fill('http://other')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(dialog(page)).toContainText('此站台已有相同路徑的規則')
  // 沒有任何目標：422 標在位址欄
  await page.locator('input[name=location-path]').fill('/empty/')
  await page.locator('input[name=location-upstream]').fill('')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(dialog(page)).toContainText('請填寫 upstream 位址或選擇對應服務')
  // 位址格式錯誤
  await page.locator('input[name=location-upstream]').fill('socket:9000')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(dialog(page)).toContainText('位址需以 http:// 或 https:// 開頭')
  await page.getByRole('button', { name: '取消' }).click()

  // 編輯 /api/ 不影響其他規則
  await page.getByRole('button', { name: '編輯規則 /api/' }).click()
  await page.locator('input[name=location-upstream]').fill('http://backend_pool')
  await page.getByRole('button', { name: '儲存規則' }).click()
  await expect(rules(page).filter({ hasText: '/api/' })).toContainText('http://backend_pool')
  await expect(rules(page).filter({ hasText: '/ws/' })).toContainText('http://socket:9000')

  // 刪除 /ws/：其餘兩條不變
  await page.getByRole('button', { name: '刪除規則 /ws/' }).click()
  const confirm = page.locator('.n-dialog')
  await expect(confirm).toContainText('確定刪除規則「/ws/」？')
  await confirm.getByRole('button', { name: '刪除' }).click()
  await expect(rules(page)).toHaveCount(2)
  await expect(rules(page).locator('.path')).toHaveText(['/', '/api/'])
})

test('服務頁只列出明確綁定的規則，刪除前提示受影響服務', async ({ page }) => {
  await page.goto(`/services/${ids.api}`)
  const proxies = page.locator('section', { hasText: '反向代理' })
  // 同站台的 `/` 綁前端、`/api/` 綁後端，各自只列出自己的規則
  await expect(proxies.locator('.location-path')).toHaveText(['/api/'])
  await expect(proxies).toContainText('rules.example.com:80')
  await page.goto(`/services/${ids.web}`)
  await expect(page.locator('section', { hasText: '反向代理' }).locator('.location-path')).toHaveText(['/'])

  await page.goto(`/nginx-sites/${ids.site}`)
  await page.getByRole('button', { name: '刪除規則 /api/' }).click()
  await expect(page.locator('.n-dialog')).toContainText('服務「規則後端」的反向代理將不再列出此規則。')
  await page.locator('.n-dialog').getByRole('button', { name: '取消' }).click()
  await expect(rules(page)).toHaveCount(2)
})

test('Tunnel 頁列出經過的存取網址，並依 Location 追蹤到各自的服務', async ({ page }) => {
  // 站台的 `/` 綁「規則前端」、`/api/` 綁「規則後端」；入口為根網址時兩條規則都會展開
  const site = (await (await page.request.get(`/api/nginx-sites/${ids.site}`)).json()) as { host: { id: number } }
  const tunnels = (await (await page.request.get('/api/tunnels')).json()) as { id: number; name: string }[]
  const tunnel = tunnels.find((t) => t.name === '規則 Tunnel') ?? (await apiPost(page, '/api/tunnels', { name: '規則 Tunnel', connectors: [{ device_id: site.host.id }] }))
  const url = 'https://rules-tunnel.example.com/'
  const response = await page.request.post('/api/access-endpoints', {
    data: { url, routes: [{ scope: 'external', method: 'tunnel_nginx', tunnel_id: tunnel.id, nginx_site_id: ids.site, internal_address: 'http://192.168.50.81:80' }] },
  })
  expect([201, 409]).toContain(response.status())

  await page.goto(`/tunnels/${tunnel.id}`)
  const entry = page.getByTestId('hostname-list').locator('> li').filter({ hasText: url })
  const paths = entry.getByTestId('exposure-path')
  await expect(paths).toHaveCount(2)
  await expect(paths.nth(0).locator('li')).toHaveText([url, '規則 Tunnel', 'Nginx rules.example.com', '/', '規則前端', '規則主機'])
  await expect(paths.nth(1).locator('li')).toHaveText([`${url}api/`, '規則 Tunnel', 'Nginx rules.example.com', '/api/', '規則後端', '規則主機'])
  await entry.getByRole('link', { name: '管理網址' }).click()
  await expect(page).toHaveURL(/\/access\/\d+$/)
})
