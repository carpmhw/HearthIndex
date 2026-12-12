import { expect, test } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

test.beforeEach(({ page }) => login(page))

test('新增 Uptime Kuma 並在 VPS 設備頁看到', async ({ page }) => {
  const vps = await apiPost(page, '/api/devices', { name: 'VPS-1', type_id: await typeId(page, 'VPS') })
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  await page.fill('input[name=service-name]', 'Uptime Kuma')
  await pick(page, page.getByTestId('service-host').locator('.n-base-selection'), 'VPS-1（VPS）')
  await page.locator('input[name=service-port]').fill('3001')
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(page.getByRole('heading', { name: 'Uptime Kuma' })).toBeVisible()

  await page.goto(`/devices/${vps.id}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-services')).toContainText('Uptime Kuma')
})

test('Nginx 站台存兩版設定並看到差異', async ({ page }) => {
  const nas = await apiPost(page, '/api/devices', { name: 'NAS-2', type_id: await typeId(page, 'NAS') })
  const nic = await apiPost(page, `/api/devices/${nas.id}/interfaces`, { mac: '00:11:32:00:22:22' })
  await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip: '192.168.50.11' })

  await page.goto('/nginx-sites')
  await page.getByRole('button', { name: '新增站台' }).click()
  await page.fill('input[name=server-name]', 'home.example.com')
  await pick(page, page.getByTestId('site-host').locator('.n-base-selection'), 'NAS-2（NAS）')
  await page.getByRole('button', { name: '儲存站台' }).click()
  await expect(page.getByRole('heading', { name: 'home.example.com:80' })).toBeVisible()

  const editor = page.locator('textarea[name=snapshot-content]')
  await editor.fill('server {\n  listen 80;\n}')
  await page.getByRole('button', { name: '存檔', exact: true }).click()
  await expect(page.getByTestId('snapshot-version')).toHaveCount(1)
  await editor.fill('server {\n  listen 443 ssl;\n}')
  await page.getByRole('button', { name: '存檔', exact: true }).click()
  await expect(page.getByTestId('snapshot-version')).toHaveCount(2)
  const diff = page.getByTestId('snapshot-diff')
  await expect(diff.locator('.added')).toContainText('listen 443 ssl;')
  await expect(diff.locator('.removed')).toContainText('listen 80;')

  await editor.fill('-----BEGIN PRIVATE KEY-----\nabc')
  await page.getByRole('button', { name: '存檔', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('第 1 行疑似含有私鑰')
})

test('登記完整對外路徑：公開網址 → Tunnel → Nginx → 服務 → VM → Proxmox', async ({ page }) => {
  const proxmox = await apiPost(page, '/api/devices', { name: 'Proxmox-1', type_id: await typeId(page, 'Proxmox 主機') })
  const vm = await apiPost(page, '/api/devices', { name: 'VM-1', type_id: await typeId(page, '虛擬機'), installed_in_id: proxmox.id })
  const homepage = await apiPost(page, '/api/services', { name: 'Homepage', host_device_id: vm.id, port: 3000, exposure: 'tunnel' })
  const sites = (await (await page.request.get('/api/nginx-sites')).json()) as { id: number; server_name: string; host: { name: string } }[]
  const site = sites.find((s) => s.host.name === 'NAS-2')!
  const nas = (await (await page.request.get(`/api/nginx-sites/${site.id}`)).json()) as { host: { id: number } }
  await page.request.put(`/api/nginx-sites/${site.id}`, {
    data: { host_device_id: nas.host.id, server_name: 'home.example.com', listen_port: 80, upstream_service_id: homepage.id },
  })

  await page.goto('/tunnels')
  await page.getByRole('button', { name: '新增 Tunnel' }).click()
  await page.fill('input[name=tunnel-name]', 'home')
  await pick(page, page.getByTestId('tunnel-host').locator('.n-base-selection'), 'Proxmox-1（Proxmox 主機）')
  await page.getByRole('button', { name: '儲存 Tunnel' }).click()
  await expect(page.getByRole('heading', { name: 'home', exact: true })).toBeVisible()

  await page.getByRole('button', { name: '新增公開網址' }).click()
  await page.fill('input[name=hostname]', 'home.example.com')
  await page.fill('input[name=internal-address]', 'http://192.168.50.11:80')
  await page.getByTestId('site-suggestion').getByRole('button', { name: '經由 home.example.com:80' }).click()
  await expect(page.getByTestId('hostname-service')).toContainText('Homepage')
  await page.getByRole('button', { name: '儲存公開網址' }).click()

  const path = page.getByTestId('exposure-path')
  await expect(path.locator('li')).toHaveText(['home.example.com', 'home', 'Nginx home.example.com', 'Homepage', 'VM-1', 'Proxmox-1'])
  await path.getByRole('link', { name: 'Proxmox-1' }).click()
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-services')).toContainText('Homepage')
  await expect(page.getByTestId('section-services')).toContainText('home.example.com')
})
