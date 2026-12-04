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
export async function pick(page: Page, trigger: ReturnType<Page['locator']>, option: string) {
  await trigger.click()
  await page.keyboard.type(option)
  await page.locator('.n-base-select-option', { hasText: new RegExp(`^${option}$`) }).first().click()
}
