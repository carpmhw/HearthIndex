import type { Page } from '@playwright/test'
import { expect, test } from './fixtures'
import { apiPost, typeId } from './helpers'

// 故障影響：四種來源、原因鏈、備援候選與限制說明。本檔可單獨執行，名稱含時間，案例只讀取這些資料。
// 「主機」承載 VM，VM 跑資料庫；「另一台」的應用使用資料庫，監控採集資料庫。
// 應用有內網站台網址，另有外網網址經通道（Connector 在主機與另一台）。
const run = Date.now()
const n = (name: string) => `影響${run}-${name}`
const siteUrl = `http://impact-${run}.lan/`
const tunnelUrl = `https://impact-${run}.example.com/`
const ids: Record<string, number> = {}

test.beforeAll(async ({ setupPage: page }) => {
  const device = async (name: string, type: string, fields = {}) =>
    (ids[name] = (await apiPost(page, '/api/devices', { name: n(name), type_id: await typeId(page, type), ...fields })).id)
  const service = async (name: string, host: string) => (ids[name] = (await apiPost(page, '/api/services', { name: n(name), host_device_id: ids[host] })).id)
  await device('主機', 'Proxmox 主機')
  await device('VM', '虛擬機', { installed_in_id: ids['主機'] })
  await device('另一台', 'NAS')
  await device('孤立', 'NAS')
  await service('資料庫', 'VM')
  await service('應用', '另一台')
  await service('監控', '另一台')
  const kinds = (await (await page.request.get('/api/dependency-kinds')).json()) as { id: number; code: string | null }[]
  for (const [user, code] of [['應用', 'database'], ['監控', 'metrics_scrape']])
    await apiPost(page, '/api/service-dependencies', { source_service_id: ids[user], target_service_id: ids['資料庫'], kind_id: kinds.find((k) => k.code === code)!.id })
  ids['站台'] = (await apiPost(page, '/api/nginx-sites', { host_device_id: ids['另一台'], server_name: `impact-${run}.lan` })).id
  await apiPost(page, `/api/nginx-sites/${ids['站台']}/locations`, { path: '/', service_id: ids['應用'] })
  ids['通道'] = (await apiPost(page, '/api/tunnels', { name: n('通道'), connectors: [{ device_id: ids['主機'] }, { device_id: ids['另一台'] }] })).id
  await apiPost(page, '/api/access-endpoints', { url: siteUrl, routes: [{ scope: 'internal', method: 'nginx', nginx_site_id: ids['站台'] }] })
  await apiPost(page, '/api/access-endpoints', {
    url: tunnelUrl,
    routes: [{ scope: 'external', method: 'tunnel', tunnel_id: ids['通道'], internal_address: 'http://localhost:80', service_id: ids['應用'] }],
  })
})

const dialog = (page: Page) => page.getByRole('dialog').filter({ hasText: '故障影響' })
const group = (page: Page, title: string) => dialog(page).getByRole('region', { name: new RegExp(`^${title}`) })
const item = (page: Page, title: string, name: string) => group(page, title).getByTestId('impact-item').filter({ has: page.getByRole('link', { name, exact: true }) })

// 從詳情頁開啟推演
async function open(page: Page, path: string, button = '故障影響') {
  await page.goto(path)
  await page.getByRole('button', { name: button, exact: true }).click()
  await expect(dialog(page)).toBeVisible()
}

test('主機：直接與可能影響、原因鏈、監控提示與限制說明，點選項目前往詳情', async ({ page }) => {
  await open(page, `/devices/${ids['主機']}`)
  await expect(dialog(page)).toContainText('僅依本機登記的關係估算')
  await expect(group(page, '直接影響').getByTestId('impact-item')).toHaveCount(2)
  await expect(item(page, '直接影響', n('VM')).getByTestId('impact-chain')).toHaveText(`${n('主機')} → ${n('VM')}（安裝於）`)
  await expect(item(page, '可能影響', n('應用')).getByTestId('impact-chain')).toHaveText(
    `${n('主機')} → ${n('VM')}（安裝於） → ${n('資料庫')}（部署於） → ${n('應用')}（依賴：資料庫）`,
  )
  await expect(item(page, '可能影響', siteUrl)).toBeVisible()
  // 應用本身受影響，換 Connector 也沒有用，不能歸到備援
  await expect(item(page, '可能影響', tunnelUrl)).toBeVisible()
  await expect(item(page, '監控可能受影響', n('監控'))).toBeVisible()
  await expect(dialog(page)).not.toContainText(n('孤立'))
  // 另一台主機沒有停機
  await expect(dialog(page).getByRole('link', { name: n('另一台'), exact: true })).toHaveCount(0)

  await item(page, '可能影響', n('應用')).getByRole('link', { name: n('應用'), exact: true }).click()
  await expect(page).toHaveURL(`/services/${ids['應用']}`)
  await expect(dialog(page)).toBeHidden()
  await expect(page.locator('.page-title')).toHaveText(n('應用'))
})

test('服務與站台：由使用方向推演', async ({ page }) => {
  await open(page, `/services/${ids['資料庫']}`)
  await expect(item(page, '可能影響', n('應用'))).toBeVisible()
  await expect(item(page, '監控可能受影響', n('監控'))).toBeVisible()
  await open(page, `/nginx-sites/${ids['站台']}`)
  await expect(dialog(page).getByTestId('impact-item')).toHaveCount(1)
  await expect(item(page, '直接影響', siteUrl).getByTestId('impact-chain')).toContainText('內網路徑經此站台')
})

test('Connector：另一台未受波及時列為可能有備援並說明候選', async ({ page }) => {
  await open(page, `/tunnels/${ids['通道']}`, `故障影響：${n('主機')} 的 Connector`)
  for (const name of [n('通道'), tunnelUrl]) {
    const alternatives = item(page, '可能有備援', name).getByTestId('impact-alternatives')
    await expect(alternatives).toContainText(`${n('通道')}（${n('另一台')}）`)
    await expect(alternatives).toContainText('同一通道的另一個 Connector')
  }
  await expect(group(page, '可能有備援')).toContainText('不保證可用')
  await expect(group(page, '直接影響')).toHaveCount(0)
})

test('沒有登記關係時說明不代表沒有影響；讀取失敗可以重試', async ({ page }) => {
  await page.route('**/api/impact/device/*', (route) => route.abort(), { times: 1 })
  await open(page, `/devices/${ids['孤立']}`)
  await expect(dialog(page).getByRole('alert')).toContainText('無法連線到伺服器')
  await expect(dialog(page)).not.toContainText('沒有登記任何')
  await dialog(page).getByRole('button', { name: '重試' }).click()
  await expect(dialog(page).getByText('沒有登記任何會受影響的對象')).toBeVisible()
  await expect(dialog(page).getByRole('alert')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog(page)).toBeHidden()
  await expect(page.getByRole('button', { name: '故障影響', exact: true })).toBeFocused()
})

// 設備與服務詳情在同類紀錄間切換時沿用同一個元件，對話框不能留著上一個對象的結果
for (const [kind, first, second] of [
  ['devices', '主機', 'VM'],
  ['services', '資料庫', '應用'],
]) {
  test(`${kind}：對話框開著按上一頁會關閉，重開後是目前對象的結果`, async ({ page }) => {
    await open(page, `/${kind}/${ids[first]}`)
    await dialog(page).getByRole('link', { name: n(second), exact: true }).first().click()
    await expect(page.locator('.page-title')).toHaveText(n(second))
    await page.getByRole('button', { name: '故障影響', exact: true }).click()
    await expect(dialog(page).getByTestId('impact-chain').first()).toContainText(`${n(second)} → `)
    await page.goBack()
    await expect(page.locator('.page-title')).toHaveText(n(first))
    await expect(dialog(page)).toBeHidden()
    await page.getByRole('button', { name: '故障影響', exact: true }).click()
    await expect(dialog(page).getByTestId('impact-chain').first()).toContainText(`${n(first)} → `)
  })
}

test('在新分頁開啟項目時保留清單；連到目前頁面的候選會關閉對話框', async ({ page, context }) => {
  await open(page, `/tunnels/${ids['通道']}`, `故障影響：${n('主機')} 的 Connector`)
  const opened = context.waitForEvent('page')
  await item(page, '可能有備援', tunnelUrl).getByRole('link', { name: tunnelUrl, exact: true }).click({ modifiers: ['ControlOrMeta'] })
  await (await opened).close()
  await expect(dialog(page)).toBeVisible()
  await item(page, '可能有備援', tunnelUrl).getByRole('link', { name: `${n('通道')}（${n('另一台')}）` }).click()
  await expect(dialog(page)).toBeHidden()
})

for (const theme of ['light', 'dark'] as const) {
  test(`360px ${theme === 'dark' ? '深色' : '淺色'}：頁首與推演結果不溢出，可用鍵盤開啟`, async ({ page }) => {
    await page.evaluate((t) => localStorage.setItem('hearthindex.appearance', t), theme)
    await page.setViewportSize({ width: 360, height: 800 })
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    for (const [path, button] of [
      [`/devices/${ids['主機']}`, '故障影響'],
      [`/services/${ids['資料庫']}`, '故障影響'],
      [`/nginx-sites/${ids['站台']}`, '故障影響'],
      [`/tunnels/${ids['通道']}`, `故障影響：${n('主機')} 的 Connector`],
    ]) {
      await page.goto(path)
      const trigger = page.getByRole('button', { name: button, exact: true })
      await trigger.press('Enter')
      await expect(dialog(page).getByTestId('impact-item').first()).toBeVisible()
      expect(await overflow(), path).toBe(0)
      expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth), path).toBeLessThanOrEqual(0)
    }
  })
}
