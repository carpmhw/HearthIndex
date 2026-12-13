import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// 存取路徑追蹤：圖的分支不交叉、Connector 部署、橘雲 Proxy、Access、未關聯位址、鍵盤跳轉，以及設備頁的服務與部署區塊。
// 「追蹤 Proxmox」→「追蹤 VM」（.111）跑「追蹤服務」:3000；「追蹤 NAS」（.112）的站台 trace.example.com：
// `/` → 追蹤服務、`/raw/` 只填位址；「追蹤 Tunnel」部署在追蹤 Mini（Docker）與追蹤 NAS（系統服務）。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const devices = (await (await page.request.get('/api/devices?q=追蹤')).json()) as { id: number; name: string }[]
  if (devices.some((d) => d.name === '追蹤 Proxmox')) {
    for (const d of devices) ids[d.name] = d.id
    ids.tunnel = ((await (await page.request.get('/api/tunnels')).json()) as { id: number; name: string }[]).find((t) => t.name === '追蹤 Tunnel')!.id
    await page.close()
    return
  }
  const device = async (name: string, type: string, extra: Record<string, unknown> = {}, ip?: [string, string]) => {
    const created = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type), ...extra })
    if (ip) {
      const nic = await apiPost(page, `/api/devices/${created.id}/interfaces`, { mac: ip[0] })
      await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip: ip[1] })
    }
    ids[name] = created.id
    return created.id
  }
  const proxmox = await device('追蹤 Proxmox', 'Proxmox 主機')
  const vm = await device('追蹤 VM', '虛擬機', { installed_in_id: proxmox }, ['00:11:32:00:33:01', '192.168.50.111'])
  const nas = await device('追蹤 NAS', 'NAS', {}, ['00:11:32:00:33:02', '192.168.50.112'])
  const mini = await device('追蹤 Mini', '迷你主機')
  const service = (await apiPost(page, '/api/services', { name: '追蹤服務', host_device_id: vm, ports: [{ host_port: 3000, transport: 'tcp', app_protocol: 'http' }] })).id
  const site = (await apiPost(page, '/api/nginx-sites', { host_device_id: nas, server_name: 'trace.example.com' })).id
  await apiPost(page, `/api/nginx-sites/${site}/locations`, { path: '/', service_id: service })
  await apiPost(page, `/api/nginx-sites/${site}/locations`, { path: '/raw/', upstream: 'http://socket:9000' })
  ids.tunnel = (await apiPost(page, '/api/tunnels', { name: '追蹤 Tunnel', connectors: [{ device_id: mini }, { device_id: nas, install_method: 'system' }] })).id
  const endpoint = (url: string, route: Record<string, unknown>) => apiPost(page, '/api/access-endpoints', { url, routes: [route] })
  await endpoint('https://trace.example.com', { scope: 'external', method: 'tunnel_nginx', tunnel_id: ids.tunnel, nginx_site_id: site, internal_address: 'http://192.168.50.112:80', dns_provider: 'cloudflare', access_protected: true })
  await endpoint('https://trace-b.example.com', { scope: 'external', method: 'tunnel', tunnel_id: ids.tunnel, internal_address: 'http://localhost:9999' })
  await endpoint('https://trace-orange.example.com', { scope: 'external', method: 'nginx', nginx_site_id: site, dns_provider: 'cloudflare', cf_proxy: 'proxied' })
  await endpoint('https://trace-grey.example.com', { scope: 'external', method: 'nginx', nginx_site_id: site, dns_provider: 'cloudflare', cf_proxy: 'dns_only' })
  await endpoint('http://192.168.50.111:3000', { scope: 'internal', method: 'direct', service_id: service })
  await page.close()
})

test.beforeEach(({ page }) => login(page))

// 手機階層清單中，某個根節點底下的子樹各列文字（直到縮排回到同層）
async function subtree(page: Page, label: string): Promise<string[]> {
  const rows = page.getByTestId('graph-list').locator('li')
  const texts = await rows.allInnerTexts()
  const depths = await rows.evaluateAll((els) => els.map((el) => Number(el.getAttribute('data-depth'))))
  const start = texts.findIndex((t) => t.includes(label) && depths[texts.indexOf(t)] === 0)
  const result: string[] = []
  for (let i = start + 1; i < texts.length && depths[i] > 0; i++) result.push(texts[i])
  return result
}

test('存取路徑圖：分支節點、Connector 部署、橘雲 Proxy、未關聯位址與鍵盤跳轉', async ({ page }) => {
  await page.goto('/graphs/exposure')
  const node = (text: string) => page.getByTestId('graph-node').filter({ hasText: text })
  await expect(node('Cloudflare Proxy')).toHaveCount(1)
  await expect(node('http://localhost:9999')).toBeVisible()
  await expect(node('http://socket:9000').first()).toBeVisible()
  // 同一個 Tunnel 依路徑各有分支節點，都連回同一個通道詳情
  const tunnels = node('追蹤 Tunnel')
  await expect(tunnels).toHaveCount(2)
  for (const link of await tunnels.evaluateAll((els) => els.map((el) => el.getAttribute('href')))) expect(link).toBe(`/tunnels/${ids.tunnel}`)
  // Connector 部署以虛線連線呈現
  await expect(page.locator('.vue-flow__edge.edge-deploy')).not.toHaveCount(0)

  // 鍵盤：Tab 到節點後按 Enter 前往詳情
  const target = node('http://localhost:9999')
  await target.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/access\/\d+$/)
})

test('手機清單：共用 Tunnel 不串錯分支，標示 Access 與 Connector', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/graphs/exposure')
  await page.getByText('清單', { exact: true }).click()
  const b = await subtree(page, 'https://trace-b.example.com/')
  expect(b.some((t) => t.includes('追蹤 Tunnel'))).toBe(true)
  expect(b.some((t) => t.includes('http://localhost:9999'))).toBe(true)
  expect(b.some((t) => t.includes('追蹤服務') || t.includes('trace.example.com'))).toBe(false)
  expect(b.filter((t) => t.includes('Connector')).length).toBe(2)

  const home = await subtree(page, 'https://trace.example.com/')
  expect(home[0]).toContain('外網・Access')
  expect(home.some((t) => t.includes('追蹤服務'))).toBe(true)
  expect(home.some((t) => t.includes('http://socket:9000'))).toBe(true)
  // 灰雲不增加 Proxy 節點，橘雲才有
  expect((await subtree(page, 'https://trace-grey.example.com/')).some((t) => t.includes('Cloudflare Proxy'))).toBe(false)
  expect((await subtree(page, 'https://trace-orange.example.com/')).some((t) => t.includes('Cloudflare Proxy'))).toBe(true)
})

test('設備頁：子設備服務列出多個入口，備援主機各自列出 Connector', async ({ page }) => {
  await page.goto(`/devices/${ids['追蹤 Proxmox']}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  const services = page.getByTestId('section-services')
  await expect(services).toContainText('追蹤服務')
  await expect(services).toContainText('追蹤 VM')
  for (const url of ['https://trace.example.com/', 'http://192.168.50.111:3000/', 'https://trace-orange.example.com/']) {
    await expect(services.getByRole('link', { name: url })).toHaveAttribute('href', url)
  }
  await expect(services).toContainText('規則 /')

  for (const [name, method] of [
    ['追蹤 Mini', 'Docker'],
    ['追蹤 NAS', '系統服務'],
  ]) {
    await page.goto(`/devices/${ids[name]}`)
    await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
    const hosted = page.getByTestId('section-hosted')
    await expect(hosted).toContainText(`本機 Connector：${method}`)
    await expect(hosted.getByRole('link', { name: '追蹤 Tunnel' })).toHaveAttribute('href', `/tunnels/${ids.tunnel}`)
  }
})
