import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// 存取網址：清單與明細、共用路徑表單、待確認紀錄、服務篩選與內網建議。
// 「入口主機」有兩個 IP（.91／.92）跑「入口服務」:8080；「入口 Nginx」（.93）有站台 portal.example.com:80，`/` → 入口服務；
// 「入口 Tunnel」部署在入口 Nginx。
const ids: Record<string, number> = {}

test.use({ permissions: ['clipboard-read', 'clipboard-write'] })

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const find = async (path: string, name: string, key = 'name') =>
    ((await (await page.request.get(`${path}?q=${encodeURIComponent(name)}`)).json()) as Record<string, unknown>[]).find((x) => x[key] === name) as { id: number } | undefined
  const device = async (name: string, type: string, ips: [string, string][]) => {
    const found = await find('/api/devices', name)
    if (found) return found
    const created = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type) })
    for (const [mac, ip] of ips) {
      const nic = await apiPost(page, `/api/devices/${created.id}/interfaces`, { mac })
      await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip })
    }
    return created
  }
  const host = await device('入口主機', '虛擬機', [
    ['00:11:32:00:32:01', '192.168.50.91'],
    ['00:11:32:00:32:02', '192.168.50.92'],
  ])
  const nginx = await device('入口 Nginx', 'NAS', [['00:11:32:00:32:03', '192.168.50.93']])
  ids.host = host.id
  ids.service = ((await find('/api/services', '入口服務')) ?? (await apiPost(page, '/api/services', { name: '入口服務', host_device_id: host.id, ports: [{ host_port: 8080, transport: 'tcp', app_protocol: 'http' }] }))).id
  const sites = (await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string }[]
  let site = sites.find((s) => s.server_name === 'portal.example.com')
  if (!site) {
    site = await apiPost(page, '/api/nginx-sites', { host_device_id: nginx.id, server_name: 'portal.example.com', listen_port: 80 })
    await apiPost(page, `/api/nginx-sites/${site.id}/locations`, { path: '/', service_id: ids.service })
  }
  ids.site = site.id
  const tunnels = (await (await page.request.get('/api/tunnels')).json()) as { id: number; name: string }[]
  ids.tunnel = (tunnels.find((t) => t.name === '入口 Tunnel') ?? (await apiPost(page, '/api/tunnels', { name: '入口 Tunnel', connectors: [{ device_id: nginx.id }] }))).id
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.getByRole('dialog')
}

async function openNewEndpoint(page: Page, url: string) {
  await page.goto('/access')
  await page.getByRole('button', { name: '新增存取網址' }).click()
  await page.fill('input[name=access-url]', url)
}

test('Split DNS：同一網址的內網經 Nginx 與外網經 Tunnel + Nginx 兩條路徑', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('sidebar').getByRole('link', { name: '存取網址' }).click()
  await expect(page).toHaveURL('/access')

  await openNewEndpoint(page, 'https://Portal.example.com')
  await dialog(page).getByText('內網', { exact: true }).click()
  await dialog(page).getByText('Nginx', { exact: true }).click()
  // 經站台時服務由 Location 決定，不顯示服務欄
  await expect(page.getByTestId('route-service')).toHaveCount(0)
  await pick(page, page.getByTestId('route-site').locator('.n-base-selection'), 'portal.example.com:80（入口 Nginx）')
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()
  await expect(page).toHaveURL(/\/access\/\d+$/)
  await expect(page.locator('.page-title')).toHaveText('https://portal.example.com/')
  ids.portal = Number(page.url().split('/').pop())

  // 外網路徑：Tunnel + Nginx，依內部位址採用站台建議；Tunnel 沒有灰雲選項
  await page.getByRole('button', { name: '新增路徑' }).click()
  await dialog(page).getByText('Tunnel + Nginx').click()
  await pick(page, page.getByTestId('route-dns').locator('.n-base-selection'), 'Cloudflare')
  await expect(dialog(page)).not.toContainText('灰雲')
  await pick(page, page.getByTestId('route-tunnel').locator('.n-base-selection'), '入口 Tunnel')
  await page.fill('input[name=route-internal-address]', 'http://192.168.50.93:80')
  await page.getByTestId('site-suggestion').getByRole('button', { name: '經由 portal.example.com:80' }).click()
  await dialog(page).getByRole('switch').click()
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()

  const routes = page.getByTestId('route-list').locator('> li')
  await expect(routes).toHaveCount(2)
  await expect(routes.nth(1)).toContainText('Access 保護')
  await expect(routes.nth(1).getByTestId('route-path').locator('li')).toHaveText(['https://portal.example.com/', '入口 Tunnel', 'Nginx portal.example.com', '/', '入口服務', '入口主機'])

  await page.goto(`/services/${ids.service}`)
  await expect(page.getByTestId('access-summary')).toContainText('內外網皆可')
  // 移除外網路徑後仍可查內網
  await page.goto(`/access/${ids.portal}`)
  await routes.nth(1).getByRole('button', { name: /^刪除/ }).click()
  await page.locator('.n-dialog').getByRole('button', { name: '刪除' }).click()
  await expect(routes).toHaveCount(1)
  await page.goto(`/services/${ids.service}`)
  await expect(page.getByTestId('access-summary')).toContainText('僅內網')
})

test('IP 網址隱藏 DNS、Proxy 與 Access；Cloudflare DNS 才有灰橘雲', async ({ page }) => {
  await openNewEndpoint(page, 'http://192.168.50.91:2283/api/')
  await expect(page.getByTestId('route-dns')).toHaveCount(0)
  await expect(dialog(page).getByRole('switch')).toHaveCount(0)
  await pick(page, page.getByTestId('route-service').locator('.n-base-selection'), '入口服務（入口主機）')
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()
  await expect(page.locator('.page-title')).toHaveText('http://192.168.50.91:2283/api/')

  // 無 Tunnel 的 Cloudflare DNS：選灰雲經 Nginx
  await openNewEndpoint(page, 'https://grey.example.com')
  await dialog(page).getByText('Nginx', { exact: true }).click()
  await expect(dialog(page)).not.toContainText('Cloudflare Proxy')
  await pick(page, page.getByTestId('route-dns').locator('.n-base-selection'), 'Cloudflare')
  await dialog(page).getByText('灰雲（僅 DNS）').click()
  await pick(page, page.getByTestId('route-site').locator('.n-base-selection'), 'portal.example.com:80（入口 Nginx）')
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()
  const route = page.getByTestId('route-list').locator('> li').first()
  await expect(route).toContainText('灰雲（僅 DNS）')
  await expect(route).not.toContainText('Tunnel')
})

test('等價網址提示既有紀錄並可把路徑加到既有網址；清單搜尋、複製與開啟', async ({ page }) => {
  await openNewEndpoint(page, 'https://portal.example.com:443/')
  await dialog(page).getByText('外網', { exact: true }).click()
  await dialog(page).getByText('Nginx', { exact: true }).click()
  await pick(page, page.getByTestId('route-site').locator('.n-base-selection'), 'portal.example.com:80（入口 Nginx）')
  await dialog(page).getByRole('button', { name: '儲存', exact: true }).click()
  const existing = page.getByTestId('existing-endpoint')
  await expect(existing).toContainText('https://portal.example.com/')
  await existing.getByRole('button', { name: '把這條路徑加到既有網址' }).click()
  await expect(page).toHaveURL(`/access/${ids.portal}`)
  await expect(page.getByTestId('route-list').locator('> li')).toHaveCount(2)

  await page.goto('/access')
  await page.getByRole('textbox', { name: '搜尋存取網址' }).fill('grey.example')
  const list = page.getByTestId('endpoint-list').locator('> li')
  await expect(list).toHaveCount(1)
  await list.first().getByRole('button', { name: '複製 https://grey.example.com/' }).click()
  await expect(page.getByText('已複製網址')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('https://grey.example.com/')
  const open = list.first().getByRole('link', { name: '另開 https://grey.example.com/' })
  await expect(open).toHaveAttribute('href', 'https://grey.example.com/')
  await expect(open).toHaveAttribute('target', '_blank')
})

test('編輯網址與刪除確認顯示路徑數量', async ({ page }) => {
  const endpoint = await apiPost(page, '/api/access-endpoints', {
    url: 'http://old.lan',
    routes: [
      { scope: 'internal', method: 'direct', service_id: ids.service },
      { scope: 'internal', method: 'nginx', nginx_site_id: ids.site },
    ],
  })
  await page.goto(`/access/${endpoint.id}`)
  await page.getByRole('button', { name: '編輯網址' }).click()
  await page.fill('input[name=endpoint-url]', 'http://new.lan:8080/')
  await page.getByRole('button', { name: '儲存網址' }).click()
  await expect(page.locator('.page-title')).toHaveText('http://new.lan:8080/')

  await page.getByRole('button', { name: '刪除', exact: true }).click()
  const confirm = page.locator('.n-dialog')
  await expect(confirm).toContainText('將一併刪除 2 條路徑')
  await confirm.getByRole('button', { name: '刪除' }).click()
  await expect(page).toHaveURL('/access')
  // 服務與站台不受影響
  expect((await page.request.get(`/api/services/${ids.service}`)).status()).toBe(200)
  expect((await page.request.get(`/api/nginx-sites/${ids.site}`)).status()).toBe(200)
})

test('待確認紀錄以原值預填核對，確認後送出網址與路徑；也可捨棄', async ({ page }) => {
  let reviews = [
    {
      id: 901,
      source: 'tunnel_hostname',
      source_id: 13,
      reason: 'conflict',
      original: { hostname: 'conflict.example.com', internal_address: 'http://192.168.50.93:80', access_protected: true },
      service: { id: ids.service, name: '入口服務' },
      nginx_site: { id: ids.site, name: 'portal.example.com:80' },
      tunnel: { id: ids.tunnel, name: '入口 Tunnel' },
    },
    { id: 902, source: 'service', source_id: 5, reason: 'missing_url', original: { name: '孤立' }, service: null, nginx_site: null, tunnel: null },
  ]
  let resolved: unknown = null
  await page.route('**/api/access-reviews', (r) => r.fulfill({ json: reviews }))
  await page.route('**/api/access-reviews/901/resolve', async (r) => {
    resolved = r.request().postDataJSON()
    reviews = reviews.filter((x) => x.id !== 901)
    await r.fulfill({ json: { id: 1, url: 'https://conflict.example.com/', scheme: 'https', host: 'conflict.example.com', port: 443, path: '/', is_ip: false, notes: null, routes: [] } })
  })
  await page.route('**/api/access-reviews/902', async (r) => {
    reviews = reviews.filter((x) => x.id !== 902)
    await r.fulfill({ status: 204 })
  })

  await page.goto('/access')
  const list = page.getByTestId('review-list')
  await expect(list).toContainText('待確認（2）')
  await expect(list).toContainText('手選服務與 Nginx 規則不一致')
  await list.locator('li', { hasText: 'conflict.example.com' }).getByRole('button', { name: '核對' }).click()
  await expect(page.locator('input[name=access-url]')).toHaveValue('https://conflict.example.com/')
  await expect(dialog(page).getByRole('radio', { name: 'Tunnel + Nginx' })).toBeChecked()
  await expect(page.getByTestId('route-tunnel')).toContainText('入口 Tunnel')
  await expect(page.getByTestId('route-site')).toContainText('portal.example.com:80')
  // 經站台不另填服務：原本手選的服務不帶入
  await expect(page.getByTestId('route-service')).toHaveCount(0)
  await dialog(page).getByRole('button', { name: '確認並建立路徑' }).click()
  await expect(list).toContainText('待確認（1）')
  expect(resolved).toMatchObject({
    url: 'https://conflict.example.com/',
    route: { scope: 'external', method: 'tunnel_nginx', tunnel_id: ids.tunnel, nginx_site_id: ids.site, service_id: null, internal_address: 'http://192.168.50.93:80', access_protected: true },
  })

  await list.locator('li', { hasText: '孤立' }).getByRole('button', { name: '捨棄' }).click()
  await page.locator('.n-dialog').getByRole('button', { name: '捨棄' }).click()
  await expect(page.getByTestId('review-list')).toHaveCount(0)
})

test('服務清單依存取範圍與連線方式篩選，服務表單不再有對外方式', async ({ page }) => {
  await page.goto('/services')
  await page.getByRole('textbox', { name: '搜尋服務' }).fill('入口服務')
  const filter = (label: string) => page.locator('.filters .n-base-selection').filter({ hasText: label })
  await pick(page, filter('存取範圍'), '內網可達')
  await expect(page.getByTestId('service-list').locator('> li')).toHaveCount(1)
  await pick(page, filter('連線方式'), '經 Tunnel')
  await expect(page.getByTestId('services-no-match')).toBeVisible()
  await page.getByRole('button', { name: '清除篩選' }).click()

  await page.getByRole('button', { name: '新增服務' }).click()
  await expect(dialog(page)).not.toContainText('對外方式')
  await expect(dialog(page)).toContainText('存取網址與對外範圍改在「存取網址」登記')
  await page.keyboard.press('Escape')

  // 服務頁新增存取網址時帶入目前的服務
  await page.goto(`/services/${ids.service}`)
  await page.getByRole('button', { name: '新增存取網址' }).click()
  await expect(dialog(page).getByRole('radio', { name: '直接連線' })).toBeChecked()
  await expect(page.getByTestId('route-service')).toContainText('入口服務')
})

test('內網建議：多 IP 可選、可調整並預覽，略過不建立，確認後不再重複建議', async ({ page }) => {
  const svc = await apiPost(page, '/api/services', { name: `建議服務-${Date.now()}`, host_device_id: ids.host, ports: [{ host_port: 3000, transport: 'tcp', app_protocol: 'http' }] })
  await page.goto(`/services/${svc.id}`)
  const panel = page.getByTestId('internal-suggestion')
  await expect(panel.getByRole('radio')).toHaveCount(2)
  await expect(page.getByTestId('suggestion-preview')).toHaveText('http://192.168.50.91:3000/')
  await panel.getByRole('button', { name: '略過' }).click()
  await expect(panel).toHaveCount(0)
  expect(((await (await page.request.get(`/api/services/${svc.id}`)).json()) as { access: { entries: unknown[] } }).access.entries).toHaveLength(0)

  // 稍後再回來：選另一個 IP、改 HTTPS 與路徑
  await page.reload()
  await panel.getByText('192.168.50.92').click()
  await pick(page, panel.locator('.n-base-selection').filter({ hasText: 'http' }), 'https')
  await panel.getByRole('textbox', { name: '路徑' }).fill('/app/')
  await expect(page.getByTestId('suggestion-preview')).toHaveText('https://192.168.50.92:3000/app/')
  await panel.getByRole('button', { name: '確認建立' }).click()
  await expect(page.getByTestId('service-urls')).toContainText('https://192.168.50.92:3000/app/')
  await expect(page.getByTestId('access-summary')).toContainText('僅內網')

  // 採用預設建議後，該網址不再出現在建議中
  await expect(page.getByTestId('suggestion-preview')).toHaveText('http://192.168.50.91:3000/')
  await panel.getByRole('button', { name: '確認建立' }).click()
  await expect(panel.getByRole('radio')).toHaveCount(1)
  await expect(panel.getByRole('radio')).toHaveAccessibleName('192.168.50.92・3000/TCP')
})
