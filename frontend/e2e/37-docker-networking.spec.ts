import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

// Docker 網路模式。「網路主機」（192.168.50.141）上的 gluetun（Bridge）由 API 建立；
// 本檔以畫面建立 qBittorrent（service:gluetun，WebUI 8080）與 Prowlarr（container:gluetun，9696）。
const ids: Record<string, number> = {}

// 測試失敗後 worker 會重跑 beforeAll；已建立的資料沿用
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  const existing = (await (await page.request.get('/api/services?q=gluetun')).json()) as { id: number; host: { id: number } }[]
  if (existing.length) {
    ids.gluetun = existing[0].id
    ids.host = existing[0].host.id
    await page.close()
    return
  }
  ids.host = (await apiPost(page, '/api/devices', { name: '網路主機', type_id: await typeId(page, '虛擬機') })).id
  const nic = await apiPost(page, `/api/devices/${ids.host}/interfaces`, { mac: '00:11:32:00:37:01' })
  await apiPost(page, `/api/interfaces/${nic.id}/ip-assignments`, { ip: '192.168.50.141' })
  ids.gluetun = (await apiPost(page, '/api/services', { name: 'gluetun', host_device_id: ids.host, network_mode: 'bridge' })).id
  await page.close()
})

test.beforeEach(({ page }) => login(page))

function dialog(page: Page) {
  return page.locator('.n-modal')
}

// 以畫面新增共用 gluetun 網路的服務，含一筆 TCP／HTTP 的主機對容器映射
async function createShared(page: Page, name: string, mode: '共用服務網路（service:）' | '共用容器網路（container:）', port: string) {
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  await page.fill('input[name=service-name]', name)
  await pick(page, page.getByTestId('service-host').locator('.n-base-selection'), '網路主機（虛擬機）')
  await pick(page, page.getByTestId('network-mode').locator('.n-base-selection'), mode)
  await pick(page, page.getByTestId('network-target').locator('.n-base-selection'), 'gluetun（網路主機）')
  await dialog(page).getByRole('button', { name: '新增連接埠' }).click()
  const row = dialog(page).getByTestId('port-row').first()
  await row.getByRole('textbox', { name: '第 1 筆用途' }).fill('WebUI')
  await row.getByRole('textbox', { name: '第 1 筆主機 Port' }).fill(port)
  await row.getByRole('textbox', { name: '第 1 筆容器 Port' }).fill(port)
  await pick(page, row.locator('.n-base-selection').nth(0), 'TCP')
  await pick(page, row.locator('.n-base-selection').nth(1), 'HTTP')
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(page.getByRole('heading', { name })).toBeVisible()
}

test('service: 與 container: 模式可保存並重開，兩端都能查到映射', async ({ page }) => {
  await createShared(page, 'qBittorrent', '共用服務網路（service:）', '8080')
  const network = page.getByTestId('service-network')
  await expect(network).toContainText('network_mode: service:gluetun')
  await expect(network).toContainText('網路主機')
  await expect(page.getByTestId('service-publisher')).toContainText('gluetun')
  // 共用本身不建立入口，內網建議以發布者主機的 IP 與映射產生
  await expect(page.getByTestId('suggestion-preview')).toHaveText('http://192.168.50.141:8080/')

  // 重開編輯：模式與對象都還在
  await page.getByRole('button', { name: '編輯' }).click()
  await expect(page.getByTestId('network-mode')).toContainText('共用服務網路（service:）')
  await expect(page.getByTestId('network-target')).toContainText('gluetun（網路主機）')
  await expect(page.getByTestId('network-syntax')).toHaveText('network_mode: service:gluetun')
  await page.keyboard.press('Escape')

  await createShared(page, 'Prowlarr', '共用容器網路（container:）', '9696')
  await expect(page.getByTestId('service-network')).toContainText('network_mode: container:gluetun')

  // 發布者一端列出兩個使用方的映射與共用者
  await page.goto(`/services/${ids.gluetun}`)
  await expect(page.getByTestId('published-ports').locator('li')).toHaveText([/Prowlarr\s*WebUI 9696→9696\/TCP/, /qBittorrent\s*WebUI 8080→8080\/TCP/])
  await expect(page.getByTestId('network-users')).toHaveText('Prowlarr、qBittorrent')

  // 相同發布者重複使用同一 TCP 主機埠會被拒絕並標在該列
  await page.goto('/services')
  await page.getByRole('button', { name: '新增服務' }).click()
  await page.fill('input[name=service-name]', 'Sonarr')
  await pick(page, page.getByTestId('service-host').locator('.n-base-selection'), '網路主機（虛擬機）')
  await pick(page, page.getByTestId('network-mode').locator('.n-base-selection'), '共用服務網路（service:）')
  await pick(page, page.getByTestId('network-target').locator('.n-base-selection'), 'gluetun（網路主機）')
  await dialog(page).getByRole('button', { name: '新增連接埠' }).click()
  const row = dialog(page).getByTestId('port-row').first()
  await row.getByRole('textbox', { name: '第 1 筆主機 Port' }).fill('8080')
  await pick(page, row.locator('.n-base-selection').nth(0), 'TCP')
  await page.getByRole('button', { name: '儲存服務' }).click()
  await expect(row).toContainText('同一發布者已有相同傳輸協定的主機埠（qBittorrent）')
  await page.keyboard.press('Escape')

  // 仍被共用的服務不能刪除
  await page.goto(`/services/${ids.gluetun}`)
  await page.getByRole('button', { name: '刪除' }).click()
  await page.locator('.n-dialog').getByRole('button', { name: '刪除' }).click()
  await expect(page.locator('.n-message')).toContainText('Prowlarr')
  await expect(page).toHaveURL(`/services/${ids.gluetun}`)
})

for (const [width, theme] of [
  [360, 'light'],
  [360, 'dark'],
  [1280, 'light'],
  [1280, 'dark'],
] as const) {
  test(`${width}px（${theme}）網路設定與發布映射不水平溢出`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    await page.goto(`/services/${ids.gluetun}`)
    await expect(page.getByTestId('published-ports').locator('li')).toHaveCount(2)
    expect(await overflow()).toBe(0)
    await page.screenshot({ path: `test-results/docker-network-publisher-${width}-${theme}.png`, fullPage: true })
    const [qbit] = (await (await page.request.get('/api/services?q=qBittorrent')).json()) as { id: number }[]
    await page.goto(`/services/${qbit.id}`)
    await page.getByRole('button', { name: '編輯' }).click()
    await expect(page.getByTestId('network-syntax')).toBeVisible()
    expect(await overflow()).toBe(0)
    expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0)
    await page.waitForTimeout(400)
    await page.screenshot({ path: `test-results/docker-network-dialog-${width}-${theme}.png` })
  })
}
