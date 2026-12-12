import { expect, test, type Page } from '@playwright/test'
import { apiPost, login, typeId } from './helpers'

// 設備詳情：頁首摘要、更多選單、桌面分類分頁與手機分段。
// 本檔設備名稱都以「DD-」開頭；另使用前面測試建立的 Proxmox-1（含 VM-1 與服務）與 NAS-2（含網卡）。
const ids: Record<string, number> = {}

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await login(page)
  // 測試失敗後 Playwright 會重跑 beforeAll，已建立的設備直接沿用
  const existing = (await (await page.request.get('/api/devices?q=DD-&include_inactive=true')).json()) as { id: number; name: string }[]
  const make = async (name: string, type: string, body: Record<string, unknown> = {}) => {
    ids[name] = existing.find((d) => d.name === name)?.id ?? (await apiPost(page, '/api/devices', { name, type_id: await typeId(page, type), ...body })).id
  }
  await make('DD-主機', 'NAS', { location: 'DD 機房' })
  await make('DD-1', 'IoT', { model: 'DD-M1', location: 'DD 機房', installed_in_id: ids['DD-主機'] })
  await make('DD-2', 'IoT')
  await make('DD-3', 'IoT', { model: 'DD-M3', location: 'DD 書房' })
  for (const name of ['Proxmox-1', 'NAS-2', 'VM-1']) {
    const found = (await (await page.request.get(`/api/devices?q=${encodeURIComponent(name)}`)).json()) as { id: number; name: string }[]
    ids[name] = found.find((d) => d.name === name)!.id
  }
  await page.close()
})

test.beforeEach(({ page }) => login(page))

// 以關鍵字「DD-」篩選清單後開啟第一台（DD-1）
async function openFirstFromList(page: Page) {
  await page.goto('/devices')
  await page.getByRole('textbox', { name: '搜尋設備' }).fill('DD-')
  await expect(page.getByTestId('device-table').locator('tbody tr')).toHaveCount(4)
  await page.getByRole('link', { name: 'DD-1', exact: true }).click()
  await expect(page).toHaveURL(`/devices/${ids['DD-1']}`)
}

function tabs(page: Page) {
  return page.getByRole('tablist', { name: '設備資料分類' })
}

test.describe('頁首摘要與操作', () => {
  test('逐台瀏覽時摘要隨設備更新，返回後篩選仍在', async ({ page }) => {
    await openFirstFromList(page)
    const summary = page.getByTestId('device-summary')
    await expect(page.getByRole('navigation', { name: '安裝位置' })).toContainText('DD-主機')
    await expect(page.locator('.page-title .device-icon')).toBeVisible()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('DD-1')
    await expect(summary).toContainText('IoT')
    await expect(summary).toContainText('使用中')
    await expect(summary).toContainText('未知')
    await expect(summary).toContainText('DD-M1')
    await expect(summary).toContainText('DD 機房')
    await expect(page.getByRole('note')).toContainText('待補資料')

    const nav = page.getByTestId('sequence-nav')
    await nav.getByRole('button', { name: '下一台' }).click()
    await expect(page).toHaveURL(`/devices/${ids['DD-2']}`)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('DD-2')
    await expect(nav.getByTestId('sequence-position')).toHaveText('第 2／4 台')
    await expect(summary).not.toContainText('DD-M1')
    await expect(summary).not.toContainText('DD 機房')
    await expect(page.getByRole('navigation', { name: '安裝位置' })).toHaveCount(0)

    await nav.getByRole('button', { name: '下一台' }).click()
    await expect(summary).toContainText('DD-M3')
    await expect(summary).toContainText('DD 書房')

    await nav.getByRole('link', { name: '回到清單' }).click()
    await expect(page.getByRole('textbox', { name: '搜尋設備' })).toHaveValue('DD-')
    await expect(page.getByTestId('device-table').locator('tbody tr')).toHaveCount(4)
  })

  test('刪除在更多選單：鍵盤開啟、取消不刪除，編輯與逐台按鈕仍可直接使用', async ({ page }) => {
    await openFirstFromList(page)
    await expect(page.getByRole('button', { name: '編輯' })).toBeVisible()
    await expect(page.getByTestId('sequence-nav').getByRole('button', { name: '下一台' })).toBeEnabled()
    await expect(page.locator('main').getByRole('button', { name: '刪除', exact: true })).toHaveCount(0)

    const more = page.getByRole('button', { name: '更多' })
    await more.focus()
    await page.keyboard.press('Enter')
    const item = page.getByRole('menuitem', { name: '刪除設備' })
    await expect(item).toBeFocused()
    await page.keyboard.press('Enter')
    const confirm = page.getByRole('dialog')
    await expect(confirm).toContainText('確定刪除「DD-1」')
    await confirm.getByRole('button', { name: '取消' }).click()
    await expect(confirm).toHaveCount(0)
    await expect(page).toHaveURL(`/devices/${ids['DD-1']}`)
    expect((await page.request.get(`/api/devices/${ids['DD-1']}`)).ok()).toBe(true)

    // 選單開啟時按 Esc 關閉並回到「更多」
    await more.click()
    await expect(item).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(item).toHaveCount(0)
    await expect(more).toBeFocused()
  })

  test('刪除仍有子設備的設備顯示參照衝突；無參照的設備可刪除', async ({ page }) => {
    await page.goto(`/devices/${ids['DD-主機']}`)
    await page.getByRole('button', { name: '更多' }).click()
    await page.getByRole('menuitem', { name: '刪除設備' }).click()
    await page.getByRole('dialog').getByRole('button', { name: '刪除' }).click()
    await expect(page.locator('.n-message')).toContainText('DD-1')
    await expect(page).toHaveURL(`/devices/${ids['DD-主機']}`)

    const temp = await apiPost(page, '/api/devices', { name: 'DD-暫存', type_id: await typeId(page, 'IoT') })
    await page.goto(`/devices/${temp.id}`)
    await page.getByRole('button', { name: '更多' }).click()
    await page.getByRole('menuitem', { name: '刪除設備' }).click()
    await page.getByRole('dialog').getByRole('button', { name: '刪除' }).click()
    await expect(page).toHaveURL(/\/devices(\?|$)/)
    expect((await page.request.get(`/api/devices/${temp.id}`)).status()).toBe(404)
  })
})

test.describe('桌面分類分頁', () => {
  test('六個分頁可用鍵盤切換，各分頁保留既有資料、連結與操作', async ({ page }) => {
    await page.goto(`/devices/${ids['Proxmox-1']}`)
    const list = tabs(page)
    await expect(list.getByRole('tab')).toHaveText(['總覽', '網路介面', '關聯設備', '服務', '購買與保固', '附件'])
    const overview = list.getByRole('tab', { name: '總覽' })
    await expect(overview).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel')).toContainText('資料可信度')
    await expect(page.getByTestId('network-summary')).toBeVisible()

    // 方向鍵移到下一個分頁並切換
    await overview.focus()
    await page.keyboard.press('ArrowRight')
    const network = list.getByRole('tab', { name: '網路介面' })
    await expect(network).toBeFocused()
    await expect(network).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('tabpanel').getByRole('button', { name: '新增網卡' })).toBeVisible()

    await page.keyboard.press('ArrowRight')
    await expect(page.getByTestId('section-children')).toContainText('VM-1')
    await expect(page.getByTestId('section-power')).toBeVisible()

    await page.keyboard.press('ArrowRight')
    await expect(page.getByTestId('section-services')).toContainText('Homepage')
    await expect(page.getByTestId('section-services')).toContainText('home.example.com')
    await expect(page.getByTestId('section-hosted')).toBeVisible()

    await page.keyboard.press('ArrowRight')
    await expect(page.getByRole('tabpanel')).toContainText('購買日')
    await expect(page.getByTestId('section-renewals')).toBeVisible()

    await page.keyboard.press('End')
    await expect(list.getByRole('tab', { name: '附件' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('attachment-input')).toBeAttached()

    await page.keyboard.press('Home')
    await expect(overview).toHaveAttribute('aria-selected', 'true')

    // 從關聯設備前往另一台時回到總覽
    await list.getByRole('tab', { name: '關聯設備' }).click()
    await page.getByTestId('section-children').getByRole('link', { name: 'VM-1' }).click()
    await expect(page).toHaveURL(`/devices/${ids['VM-1']}`)
    await expect(tabs(page).getByRole('tab', { name: '總覽' })).toHaveAttribute('aria-selected', 'true')
  })

  test('空區段收合並標示「無」，新增網卡後停留在網路介面', async ({ page }) => {
    await page.goto(`/devices/${ids['DD-3']}`)
    await tabs(page).getByRole('tab', { name: '網路介面' }).click()
    const section = page.getByTestId('section-network')
    await expect(section).not.toHaveAttribute('open', '')
    await expect(section.locator('summary .count')).toHaveText('無')
    await section.getByRole('button', { name: '新增網卡' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('textbox', { name: '名稱' }).fill('DD-網卡')
    await dialog.getByRole('button', { name: '儲存網卡' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(tabs(page).getByRole('tab', { name: '網路介面' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByTestId('interface')).toContainText('DD-網卡')

    await tabs(page).getByRole('tab', { name: '附件' }).click()
    const attachments = page.getByTestId('section-attachments')
    await expect(attachments.locator('summary .count')).toHaveText('無')
    await attachments.locator('summary').click()
    await page.getByTestId('attachment-input').setInputFiles({ name: 'DD-說明.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n%%EOF\n') })
    await expect(page.getByTestId('attachments')).toContainText('DD-說明.pdf')
    await expect(tabs(page).getByRole('tab', { name: '附件' })).toHaveAttribute('aria-selected', 'true')
  })
})

test.describe('手機分段', () => {
  test('360px 使用分段：網路與服務有資料時展開、空段收合，無重複控制項', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 })
    await page.goto(`/devices/${ids['Proxmox-1']}`)
    await expect(tabs(page)).toHaveCount(0)
    await expect(page.getByTestId('section-services')).toHaveAttribute('open', '')
    await expect(page.getByTestId('section-children')).not.toHaveAttribute('open', '')
    await expect(page.getByTestId('section-attachments')).not.toHaveAttribute('open', '')
    await expect(page.getByTestId('section-attachments').locator('summary .count')).toHaveText('無')
    await expect(page.getByRole('button', { name: '新增網卡' })).toHaveCount(1)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)

    await page.goto(`/devices/${ids['NAS-2']}`)
    await expect(page.getByTestId('section-network')).toHaveAttribute('open', '')

    // 767 → 768：改用分頁，新增網卡仍只有一個
    await page.setViewportSize({ width: 767, height: 760 })
    await expect(tabs(page)).toHaveCount(0)
    await page.setViewportSize({ width: 768, height: 760 })
    await expect(tabs(page)).toBeVisible()
    await expect(page.getByRole('button', { name: '新增網卡' })).toHaveCount(0)
    await tabs(page).getByRole('tab', { name: '網路介面' }).click()
    await expect(page.getByRole('button', { name: '新增網卡' })).toHaveCount(1)
  })

  test('手機上傳附件後仍在附件分段看到結果', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 })
    await page.goto(`/devices/${ids['DD-2']}`)
    const attachments = page.getByTestId('section-attachments')
    await attachments.locator('summary').click()
    await page.getByTestId('attachment-input').setInputFiles({ name: 'DD-手機.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\n%%EOF\n') })
    await expect(page.getByTestId('attachments')).toContainText('DD-手機.pdf')
    await expect(attachments).toHaveAttribute('open', '')
  })
})
