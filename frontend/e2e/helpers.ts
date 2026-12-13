import { expect, type Page } from '@playwright/test'

export const ADMIN = { username: 'admin', password: 'correct horse battery' }

// 以 UI 登入；管理員帳號由 01-auth 測試建立，後續測試檔都依賴它。
export async function login(page: Page) {
  await page.goto('/login')
  await page.fill('input[name=username]', ADMIN.username)
  await page.fill('input[name=password]', ADMIN.password)
  await page.getByRole('button', { name: '登入' }).click()
  await expect(page).toHaveURL('/')
}

// 從可篩選的 Naive UI 下拉選單選一個選項：選單使用虛擬捲動，先輸入文字篩選讓目標選項出現再點選。
// 關閉過的選單會隱藏留在頁面上，只找可見的選項，同一頁有多個相同選項的選單時才不會點到別的選單。
export async function pick(page: Page, trigger: ReturnType<Page['locator']>, option: string) {
  await trigger.click()
  await page.keyboard.type(option)
  await page.locator('.n-base-select-option:visible', { hasText: new RegExp(`^${option}$`) }).first().click()
}

// 端對端測試的資料目錄（與 playwright.config.ts 相同）；測試用掃描器讀取其中的 scan.json。
export const E2E_DATA_DIR = new URL('../.e2e-data/', import.meta.url)

// 第二期流程依賴測試用掃描器與通知檔，對已部署的容器執行時無法使用。
export const usesFixtures = !process.env.E2E_BASE_URL

// 指定下一次掃描「看到」的設備。
export async function setScanResult(hosts: { ip: string; mac: string }[]) {
  const { writeFile } = await import('node:fs/promises')
  await writeFile(new URL('scan.json', E2E_DATA_DIR), JSON.stringify(hosts))
}

// 以台北時間計算 N 天後的日期字串（YYYY-MM-DD）。
export function taipeiDate(offsetDays: number): string {
  const d = new Date(Date.now() + offsetDays * 86400000)
  return d.toLocaleDateString('sv-SE', { timeZone: 'Asia/Taipei' })
}

// 以目前登入的 session 直接呼叫 API 建立測試前置資料，避免每個情境都重走 UI。
export async function apiPost<T = { id: number }>(page: Page, path: string, body: unknown): Promise<T> {
  const response = await page.request.post(path, { data: body })
  expect(response.ok(), `${path} ${await response.text()}`).toBeTruthy()
  return (await response.json()) as T
}

// 依名稱取得設備類型 id。
export async function typeId(page: Page, name: string): Promise<number> {
  const types = (await (await page.request.get('/api/device-types')).json()) as { id: number; name: string }[]
  return types.find((t) => t.name === name)!.id
}
