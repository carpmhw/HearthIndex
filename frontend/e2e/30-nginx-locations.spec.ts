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
  ids.web = ((await find('/api/services', '規則前端')) ?? (await apiPost(page, '/api/services', { name: '規則前端', host_device_id: vm.id, port: 3000 }))).id
  ids.api = ((await find('/api/services', '規則後端')) ?? (await apiPost(page, '/api/services', { name: '規則後端', host_device_id: vm.id, port: 8000 }))).id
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

test('公開網址手選服務與根路徑規則不同時，Tunnel 頁提示待核對且保留手選服務', async ({ page }) => {
  // 站台的 `/` 綁「規則前端」：一個公開網址手選「規則後端」（衝突），另一個不選（依根路徑對應前端）
  const site = (await (await page.request.get(`/api/nginx-sites/${ids.site}`)).json()) as { host: { id: number } }
  const tunnels = (await (await page.request.get('/api/tunnels')).json()) as { id: number; name: string }[]
  const tunnel = tunnels.find((t) => t.name === '規則 Tunnel') ?? (await apiPost(page, '/api/tunnels', { name: '規則 Tunnel', connectors: [{ device_id: site.host.id }] }))
  const detail = (await (await page.request.get(`/api/tunnels/${tunnel.id}`)).json()) as { hostnames: { hostname: string }[] }
  const existing = new Set(detail.hostnames.map((h) => h.hostname))
  const hostnames: [string, number | null][] = [
    ['rules-conflict.example.com', ids.api],
    ['rules-root.example.com', null],
  ]
  for (const [hostname, service] of hostnames) {
    if (existing.has(hostname)) continue
    await apiPost(page, `/api/tunnels/${tunnel.id}/hostnames`, {
      hostname,
      internal_address: 'http://192.168.50.81:80',
      nginx_site_id: ids.site,
      service_id: service,
    })
  }

  await page.goto(`/tunnels/${tunnel.id}`)
  const entry = (hostname: string) => page.getByTestId('hostname-list').locator('> li').filter({ hasText: hostname })

  const conflict = entry('rules-conflict.example.com')
  await expect(conflict.getByTestId('exposure-path').locator('li')).toHaveText(['rules-conflict.example.com', '規則 Tunnel', 'Nginx rules.example.com', '規則後端', '規則主機'])
  await expect(conflict.getByTestId('path-review')).toHaveText('Nginx 根路徑 / 指向「規則前端」，與此公開網址指定的服務不同，待核對')

  const root = entry('rules-root.example.com')
  await expect(root.getByTestId('exposure-path').locator('li')).toHaveText(['rules-root.example.com', '規則 Tunnel', 'Nginx rules.example.com', '規則前端', '規則主機'])
  await expect(root.getByTestId('path-review')).toHaveCount(0)
})
