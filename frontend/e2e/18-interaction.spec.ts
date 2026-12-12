import { expect, test } from '@playwright/test'
import { login } from './helpers'

// 鍵盤焦點與懸停回饋：焦點要有可見外框，資料列懸停只改底色不位移，減少動態時不做轉場。
// 依賴前面測試建立的管理員與設備資料。

test('鍵盤聚焦導覽與主要操作時有可見外框', async ({ page }) => {
  await login(page)
  await page.goto('/devices')
  const nav = page.getByRole('navigation', { name: '主選單' }).getByRole('link', { name: '設備', exact: true })
  await nav.focus()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(nav).toBeFocused()
  const outline = await nav.evaluate((el) => {
    const s = getComputedStyle(el)
    return { style: s.outlineStyle, width: parseFloat(s.outlineWidth) }
  })
  expect(outline.style).not.toBe('none')
  expect(outline.width).toBeGreaterThanOrEqual(2)

  const add = page.getByRole('button', { name: '新增設備' })
  await add.focus()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(add).toBeFocused()
  // Naive 按鈕的焦點以外框或底色變化呈現，至少其一要和未聚焦時不同
  const focusedLook = await add.evaluate((el) => getComputedStyle(el).outlineStyle + getComputedStyle(el).backgroundColor)
  await page.locator('main').click({ position: { x: 5, y: 5 } })
  const blurredLook = await add.evaluate((el) => getComputedStyle(el).outlineStyle + getComputedStyle(el).backgroundColor)
  expect(focusedLook).not.toBe(blurredLook)
})

test('資料列懸停只改底色、內容不位移', async ({ page }) => {
  await login(page)
  await page.goto('/devices')
  const row = page.getByTestId('device-table').locator('tbody tr').nth(1)
  const cell = row.locator('td').first()
  await expect(cell).toBeVisible()
  const before = { box: await cell.boundingBox(), bg: await cell.evaluate((el) => getComputedStyle(el).backgroundColor) }
  await row.hover()
  await expect.poll(() => cell.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe(before.bg)
  expect(await cell.boundingBox()).toEqual(before.box)
})

test('減少動態時導覽與連結沒有轉場', async ({ page }) => {
  await login(page)
  const link = page.getByRole('navigation', { name: '主選單' }).getByRole('link', { name: '設備', exact: true })
  expect(await link.evaluate((el) => getComputedStyle(el).transitionDuration)).not.toBe('0s')

  await page.emulateMedia({ reducedMotion: 'reduce' })
  const durations = await link.evaluate((el) => getComputedStyle(el).transitionDuration.split(',').map((v) => v.trim()))
  expect(durations.every((v) => v === '0s')).toBe(true)
})
