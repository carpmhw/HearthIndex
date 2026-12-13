import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// IP 位址核對：主機換 IP 後，直接連線網址、Location upstream、Tunnel 內部位址三類紀錄的候選、預覽、更新與保留。
// 「核對 VM」（.121 → .131）跑「核對服務」:8000；「核對 NAS」（.122 → .132）的站台 check.example.com 有 `/check/`
// 以 IP upstream 指向核對服務；外網經「核對 Tunnel」+ Nginx 到 NAS。
const ids: Record<string, number> = {}

// 只在第一次建立資料時換 IP；失敗重跑時沿用既有狀態
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const devices = (await (await page.request.get('/api/devices?q=核對')).json()) as { id: number; name: string }[]
  const site = ((await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string }[]).find((s) => s.server_name === 'check.example.com')
  if (devices.some((d) => d.name === '核對 VM') && site) {
    ids.site = site.id
    await page.close()
    return
  }
  const device = async (name: string, type: string, mac: string, ip: string) => {
    const created = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type) })
    const nic = await apiPost(page, `/api/devices/${created.id}/interfaces`, { mac })
    const assignment = await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip })
    return { id: created.id, assignment: assignment.id }
  }
  const vm = await device('核對 VM', '虛擬機', '00:11:32:00:34:01', '192.168.50.121')
  const nas = await device('核對 NAS', 'NAS', '00:11:32:00:34:02', '192.168.50.122')
  const service = (await apiPost(page, '/api/services', { name: '核對服務', host_device_id: vm.id, ports: [{ host_port: 8000, transport: 'tcp', app_protocol: 'http' }] })).id
  ids.site = (await apiPost(page, '/api/nginx-sites', { host_device_id: nas.id, server_name: 'check.example.com' })).id
  await apiPost(page, `/api/nginx-sites/${ids.site}/locations`, { path: '/check/', upstream: 'http://192.168.50.121:8000/x/', service_id: service })
  const tunnel = (await apiPost(page, '/api/tunnels', { name: '核對 Tunnel', connectors: [{ device_id: nas.id }] })).id
  await apiPost(page, '/api/access-endpoints', { url: 'http://192.168.50.121:8000', routes: [{ scope: 'internal', method: 'direct', service_id: service }] })
  await apiPost(page, '/api/access-endpoints', {
    url: 'https://check.example.com',
    routes: [{ scope: 'external', method: 'tunnel_nginx', tunnel_id: tunnel, nginx_site_id: ids.site, internal_address: 'http://192.168.50.122:80' }],
  })
  for (const [assignment, ip] of [
    [vm.assignment, '192.168.50.131'],
    [nas.assignment, '192.168.50.132'],
  ] as const) {
    const moved = await page.request.put(`/api/ip-assignments/${assignment}`, { data: { ip } })
    expect(moved.ok()).toBeTruthy()
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function issue(page: Page, field: string, text: string) {
  return page.getByTestId('address-review').getByTestId(`address-issue-${field}`).filter({ hasText: text })
}

test('直接連線網址：預覽後更新本機紀錄，路徑移到新網址', async ({ page }) => {
  await page.goto('/access')
  const item = issue(page, 'url', 'http://192.168.50.121:8000/')
  await expect(item).toContainText('核對 VM')
  await expect(item.getByTestId('address-preview')).toHaveText('http://192.168.50.131:8000/')
  await item.getByRole('button', { name: '更新本機紀錄' }).click()
  await expect(item).toHaveCount(0)
  await expect(page.getByTestId('endpoint-list')).toContainText('http://192.168.50.131:8000/')
})

test('Tunnel 內部位址以站台主機為準；保留原值後不再提示，仍可在已保留中更新', async ({ page }) => {
  await page.goto('/access')
  const item = issue(page, 'internal_address', 'check.example.com')
  await expect(item).toContainText('核對 NAS')
  await expect(item.getByTestId('address-preview')).toHaveText('http://192.168.50.132:80')
  await item.getByRole('button', { name: '保留原值' }).click()
  await expect(item).toHaveCount(0)

  await page.reload()
  await expect(issue(page, 'internal_address', 'check.example.com')).toHaveCount(0)
  await page.getByTestId('address-review').getByRole('switch').click()
  const held = issue(page, 'internal_address', 'check.example.com')
  await expect(held).toContainText('已保留')
  await expect(held.getByRole('button', { name: '保留原值' })).toHaveCount(0)
  await held.getByRole('button', { name: '更新本機紀錄' }).click()
  await expect(held).toHaveCount(0)
  const endpoint = ((await (await page.request.get('/api/access-endpoints?q=check.example.com')).json()) as { routes: { internal_address: string }[] }[])[0]
  expect(endpoint.routes[0].internal_address).toBe('http://192.168.50.132:80')
})

test('Location upstream：只換主機 IP，保留 Port 與路徑', async ({ page }) => {
  await page.goto('/access')
  const item = issue(page, 'upstream', 'check.example.com:80 /check/')
  await expect(item.getByTestId('address-preview')).toHaveText('http://192.168.50.131:8000/x/')
  await item.getByRole('button', { name: '更新本機紀錄' }).click()
  await expect(item).toHaveCount(0)
  await page.goto(`/nginx-sites/${ids.site}`)
  await expect(page.getByTestId('location-list')).toContainText('http://192.168.50.131:8000/x/')
})
