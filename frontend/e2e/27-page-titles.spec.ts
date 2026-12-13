import { expect, test, type Page } from '@playwright/test'
import { login } from './helpers'

// 瀏覽器分頁標題：各頁「頁面名稱｜HearthIndex」，設備詳情載入後加上設備名稱，切換、失敗與登出不殘留。
// 依賴 09 號的服務、Nginx 站台、Tunnel，17 號的「導覽-A／B／C」設備（依名稱排序相鄰）。
const SUFFIX = '｜HearthIndex'

async function firstId(page: Page, path: string): Promise<number> {
  return ((await (await page.request.get(path)).json()) as { id: number }[])[0].id
}

async function deviceId(page: Page, name: string): Promise<number> {
  const list = (await (await page.request.get(`/api/devices?q=${encodeURIComponent(name)}&include_inactive=true`)).json()) as { id: number; name: string }[]
  return list.find((d) => d.name === name)!.id
}

test.beforeEach(({ page }) => login(page))

test('直接開啟各頁顯示對應頁名，查詢參數不寫入標題', async ({ page }) => {
  const device = await deviceId(page, '導覽-A')
  const pages: [string, string][] = [
    ['/', '首頁'],
    ['/devices', '設備'],
    ['/devices/pending', '待補資料'],
    ['/devices/new', '新增設備'],
    [`/devices/${device}/edit`, '編輯設備'],
    ['/networks', '網段與 IP'],
    ['/discovered', '待確認設備'],
    ['/renewals', '到期項目'],
    ['/scan', '掃描'],
    ['/services', '服務'],
    [`/services/${await firstId(page, '/api/services')}`, '服務詳細'],
    ['/nginx-sites', 'Nginx 站台'],
    [`/nginx-sites/${await firstId(page, '/api/nginx-sites')}`, 'Nginx 站台詳細'],
    ['/tunnels', 'Cloudflare Tunnel'],
    [`/tunnels/${await firstId(page, '/api/tunnels')}`, 'Tunnel 詳細'],
    ['/ip-overview?network=1', 'IP 總覽'],
    ['/graphs/power', '關聯圖'],
    ['/notifications', '通知'],
    ['/device-types', '設備類型'],
    ['/dependency-kinds', '關聯類型'],
    ['/import', '匯入 Excel'],
    ['/export', '匯出備份'],
  ]
  for (const [path, title] of pages) {
    await page.goto(path)
    await expect(page, path).toHaveTitle(title + SUFFIX)
  }
})

test('站內切換與返回依序更新標題', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveTitle('首頁' + SUFFIX)
  const nav = page.getByTestId('sidebar')
  await nav.getByRole('link', { name: 'IP 總覽' }).click()
  await expect(page).toHaveTitle('IP 總覽' + SUFFIX)
  await nav.getByRole('link', { name: '關聯圖' }).click()
  await expect(page).toHaveTitle('關聯圖' + SUFFIX)
  await page.goBack()
  await expect(page).toHaveURL(/\/ip-overview/)
  await expect(page).toHaveTitle('IP 總覽' + SUFFIX)
})

test('逐台切換顯示各自名稱，等待與讀取失敗用通用頁名，離開後不殘留', async ({ page }) => {
  const [a, b] = [await deviceId(page, '導覽-A'), await deviceId(page, '導覽-B')]
  await page.goto('/devices')
  await page.getByRole('textbox', { name: '搜尋設備' }).fill('導覽-')
  await page.getByRole('link', { name: '導覽-A' }).first().click()
  await expect(page).toHaveURL(`/devices/${a}`)
  await expect(page).toHaveTitle('導覽-A｜設備詳細' + SUFFIX)

  // 延遲回應：等待期間只顯示通用頁名
  let release: () => void = () => {}
  const gate = new Promise<void>((r) => (release = r))
  await page.route(`**/api/devices/${b}/overview`, async (route) => {
    await gate
    await route.continue()
  })
  await page.getByRole('button', { name: '下一台' }).click()
  await expect(page).toHaveURL(`/devices/${b}`)
  await expect(page).toHaveTitle('設備詳細' + SUFFIX)
  release()
  await expect(page).toHaveTitle('導覽-B｜設備詳細' + SUFFIX)

  // 讀取失敗：不沿用上一台的名稱
  await page.route(`**/api/devices/${a}/overview`, (route) =>
    route.fulfill({ status: 500, json: { detail: { code: 'boom', message: '伺服器錯誤', field: null, conflicts: [] } } }),
  )
  await page.getByRole('button', { name: '上一台' }).click()
  await expect(page).toHaveURL(`/devices/${a}`)
  await expect(page).toHaveTitle('設備詳細' + SUFFIX)
  await page.unroute(`**/api/devices/${a}/overview`)

  // 離開詳情不殘留設備名稱；返回後重新載入才再顯示
  await page.goto(`/devices/${b}`)
  await expect(page).toHaveTitle('導覽-B｜設備詳細' + SUFFIX)
  await page.getByTestId('sidebar').getByRole('link', { name: '到期項目' }).click()
  await expect(page).toHaveTitle('到期項目' + SUFFIX)
  await page.goBack()
  await expect(page).toHaveTitle('導覽-B｜設備詳細' + SUFFIX)
})

test('從設備詳情登出及登入保護轉向後為登入頁名，不含設備名稱或返回網址', async ({ page }) => {
  const a = await deviceId(page, '導覽-A')
  await page.goto(`/devices/${a}`)
  await expect(page).toHaveTitle('導覽-A｜設備詳細' + SUFFIX)
  await page.getByTestId('sidebar').getByRole('button', { name: '登出' }).click()
  await expect(page).toHaveURL(/\/login/)
  await expect(page).toHaveTitle('登入' + SUFFIX)

  await page.goto(`/devices/${a}`)
  await expect(page).toHaveURL(/\/login\?next=/)
  await expect(page).toHaveTitle('登入' + SUFFIX)

  // 登入後回到原設備，標題換成該設備
  await page.fill('input[name=username]', 'admin')
  await page.fill('input[name=password]', 'correct horse battery')
  await page.getByRole('button', { name: '登入' }).click()
  await expect(page).toHaveURL(`/devices/${a}`)
  await expect(page).toHaveTitle('導覽-A｜設備詳細' + SUFFIX)
})
