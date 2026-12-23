import { expect, test } from './fixtures'
import { apiPost, typeId } from './helpers'

test('鍵盤搜尋保留原清單，Esc 回到原欄位', async ({ page }) => {
  const name = `全域測試${Date.now()}`
  const device = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, 'IoT') })
  const second = await apiPost(page, '/api/devices', { name: `${name}-B`, type_id: await typeId(page, 'IoT') })
  await page.locator('#home-search').fill(name)
  await page.getByRole('button', { name: '搜尋', exact: true }).click()
  const original = page.getByLabel('搜尋設備', { exact: true })
  await expect(original).toHaveValue(name)
  await original.focus()
  await page.keyboard.press('Control+k')
  const input = page.getByRole('combobox', { name: '全域搜尋' })
  await expect(input).toBeFocused()
  await input.fill(name)
  await expect(page.getByRole('option')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await expect(original).toBeFocused()
  await page.keyboard.press('Meta+k')
  await expect(input).toHaveValue('')
  await input.fill(name)
  await expect(page.getByRole('option')).toHaveCount(2)
  const selected = page.getByRole('option', { selected: true })
  await input.press('ArrowDown')
  await expect(selected).toContainText(`${name}-B`)
  await input.press('ArrowUp')
  await expect(selected).toContainText(`#${device.id}`)
  await input.press('ArrowDown')
  await input.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/devices/${second.id}$`))
  await page.goBack()
  await expect(original).toHaveValue(name)
})

test('編輯網址期間不開啟第二層搜尋，保留原草稿', async ({ page }) => {
  const endpoint = await apiPost(page, '/api/access-endpoints', {
    url: `http://draft-${Date.now()}.lan`,
    routes: [{ scope: 'internal', method: 'direct', internal_address: 'http://localhost:8080' }],
  })
  await page.goto(`/access/${endpoint.id}`)
  await page.getByRole('button', { name: '編輯網址' }).click()
  const field = page.locator('[name=endpoint-url]')
  await field.fill('http://unsaved.lan')
  await field.press('Control+k')
  await expect(field).toBeFocused()
  await expect(page.getByRole('combobox', { name: '全域搜尋' })).toBeHidden()
  await expect(field).toHaveValue('http://unsaved.lan')
})

test('網卡導向設備，同類站台與通道切換時重新顯示目標紀錄', async ({ page }) => {
  const suffix = Date.now()
  const host = await apiPost(page, '/api/devices', { name: `跨類${suffix}`, type_id: await typeId(page, 'NAS') })
  await apiPost(page, `/api/devices/${host.id}/interfaces`, { mac: '02:FE:46:AA:09:17' })
  const input = page.getByRole('combobox', { name: '全域搜尋' })
  await page.keyboard.press('Control+k')
  await input.fill('02fe46aa0917')
  await page.getByRole('option').click()
  await expect(page).toHaveURL(new RegExp(`/devices/${host.id}$`))
  for (const path of ['nginx-sites', 'tunnels']) {
    // 兩筆共用主機，確認切換後畫面不會停在第一筆。
    const create = (name: string) => apiPost(page, `/api/${path}`, path === 'tunnels'
      ? { name, connectors: [{ device_id: host.id }] }
      : { server_name: name, host_device_id: host.id, listen_port: 80 })
    const first = await create(`a-${path}-${suffix}.lan`)
    const target = `b-${path}-${suffix}.lan`
    await create(target)
    await page.goto(`/${path}/${first.id}`)
    await expect(page.locator('.page-title')).toContainText(`a-${path}`)
    await page.keyboard.press('Control+k')
    await input.fill(target)
    await page.getByRole('option').click()
    await expect(page.locator('.page-title')).toContainText(target)
  }
})

test('空結果、失敗重試、桌機與手機深淺色及點擊跳轉', async ({ page }) => {
  const name = `測試主機${Date.now()}`
  const device = await apiPost(page, '/api/devices', { name, type_id: await typeId(page, 'IoT') })
  await page.getByRole('button', { name: '全域搜尋' }).click()
  const input = page.getByRole('combobox', { name: '全域搜尋' })
  await input.fill(`${name}無結果`)
  await expect(page.getByText('找不到符合的紀錄')).toBeVisible()
  await page.route('**/api/search', route => route.abort(), { times: 1 })
  await input.fill(name)
  await page.getByRole('button', { name: '重試' }).click()
  await expect(page.getByRole('option')).toHaveCount(1)
  await input.press('Escape')
  for (const width of [1280, 360]) {
    await page.setViewportSize({ width, height: 800 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate(t => localStorage.setItem('hearthindex.appearance', t), theme)
      await page.reload()
      await page.getByRole('button', { name: '全域搜尋' }).click()
      await input.fill(name)
      await expect(page.getByRole('option')).toHaveCount(1)
      expect(await page.getByRole('dialog').evaluate(el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      await page.screenshot({ path: `test-results/search-${width}-${theme}.png` })
    }
  }
  await page.getByRole('option').click()
  await expect(page).toHaveURL(new RegExp(`/devices/${device.id}$`))
})
