import { expect, test } from '@playwright/test'
import { apiPost, login, pick, typeId } from './helpers'

const PDF = Buffer.from('%PDF-1.7\n%e2e invoice\n')

test.beforeEach(({ page }) => login(page))

async function deviceId(page: import('@playwright/test').Page, name: string) {
  const list = (await (await page.request.get('/api/devices?include_inactive=true')).json()) as { id: number; name: string }[]
  return list.find((d) => d.name === name)!.id
}

test('上傳 PDF 附件、預覽並出現在打包檔', async ({ page }) => {
  await page.goto(`/devices/${await deviceId(page, 'NAS-2')}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '附件' }).click()
  const section = page.getByTestId('section-attachments')
  await section.locator('summary').click()
  await page.getByTestId('attachment-input').setInputFiles({ name: '發票.pdf', mimeType: 'application/pdf', buffer: PDF })
  const link = page.getByTestId('attachments').getByRole('link', { name: '發票.pdf' })
  await expect(link).toBeVisible()
  const preview = await page.request.get((await link.getAttribute('href'))!)
  expect(preview.headers()['content-disposition']).toMatch(/^inline/)
  expect(await preview.body()).toEqual(PDF)

  const archive = await page.request.get('/api/export/attachments')
  expect(archive.headers()['content-type']).toBe('application/zip')
  expect((await archive.body()).includes(Buffer.from('NAS-2/'))).toBeTruthy()
})

test('設備詳細頁：桌面各分頁展開有資料的區塊，手機只展開網路與服務', async ({ page }) => {
  const id = await deviceId(page, 'Proxmox-1')
  await page.goto(`/devices/${id}`)
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '服務' }).click()
  await expect(page.getByTestId('section-services')).toHaveAttribute('open', '')
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '關聯設備' }).click()
  await expect(page.getByTestId('section-children')).toHaveAttribute('open', '')
  await page.getByRole('tablist', { name: '設備資料分類' }).getByRole('tab', { name: '附件' }).click()
  await expect(page.getByTestId('section-attachments')).not.toHaveAttribute('open', '')
  await expect(page.getByTestId('section-attachments').locator('summary')).toContainText('無')

  await page.setViewportSize({ width: 360, height: 760 })
  await page.reload()
  await expect(page.getByTestId('section-services')).toHaveAttribute('open', '')
  await expect(page.getByTestId('section-children')).not.toHaveAttribute('open', '')
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
})

test('IP 總覽：從可用位址配置 .52 並即時更新', async ({ page }) => {
  await page.goto('/ip-overview')
  await page.getByText('清單', { exact: true }).click()
  await pick(page, page.getByTestId('status-filter').locator('.n-base-selection'), '可用')
  const row = page.getByTestId('ip-list').locator('li', { hasText: /^192\.168\.50\.52\b/ })
  await row.getByRole('button').click()
  await pick(page, page.getByTestId('assign-device').locator('.n-base-selection'), 'NAS-2（NAS）')
  await page.getByTestId('assign-interface').click()
  await page.locator('.n-base-select-option', { hasText: '新增一張網卡' }).click()
  await page.getByRole('button', { name: '配置 IP' }).click()
  await expect(page.locator('.n-message', { hasText: '已配置 192.168.50.52' })).toBeVisible()
  await expect(page.getByTestId('ip-list').locator('li', { hasText: /^192\.168\.50\.52\b/ })).toHaveCount(0)

  await pick(page, page.getByTestId('status-filter').locator('.n-base-selection'), '已配置')
  await expect(page.getByTestId('ip-list').locator('li', { hasText: '192.168.50.52' })).toContainText('NAS-2')
})

test('五種關聯圖都能開啟並點節點跳轉', async ({ page }) => {
  // 供電與接線關係：UPS-E2E 供電給「機櫃主機」，客廳電視接到 Switch-E2E
  const ups = await apiPost(page, '/api/devices', { name: 'UPS-E2E', type_id: await typeId(page, 'UPS') })
  await apiPost(page, '/api/devices', { name: '機櫃主機', type_id: await typeId(page, '迷你主機'), power_supply: 'ups', power_source_id: ups.id })
  const sw = await apiPost(page, '/api/devices', { name: 'Switch-E2E', type_id: await typeId(page, '交換器') })
  await apiPost(page, `/api/devices/${await deviceId(page, '客廳電視')}/interfaces`, { label: 'eth0', connected_to_id: sw.id, port: 'Port 3' })

  const cases: [string, string, RegExp][] = [
    ['hosts', 'VM-1', /\/devices\/\d+$/],
    ['exposure', 'https://home.example.com/', /\/access\/\d+$/],
    ['power', '機櫃主機', /\/devices\/\d+$/],
    ['wiring', 'Switch-E2E', /\/devices\/\d+$/],
  ]
  for (const [kind, label, target] of cases) {
    await page.goto(`/graphs/${kind}`)
    const node = page.getByTestId('graph-node').filter({ hasText: label }).first()
    await expect(node).toBeVisible()
    await node.click()
    await expect(page).toHaveURL(target)
  }
  await page.goto('/graphs/zones')
  await page.getByTestId('zone-bars').first().getByRole('link', { name: /IoT/ }).click()
  await expect(page).toHaveURL(/\/ip-overview\?network=\d+&zone=\d+/)
  await expect(page.getByTestId('zone-filter')).toContainText('IoT')
})
