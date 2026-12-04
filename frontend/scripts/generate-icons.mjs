// 從唯一來源 icons/icon.svg 產生網站圖示：圓角的 favicon.svg，以及 iOS 與 manifest 用的 PNG。
// 產圖使用專案已有的 Playwright Chromium，不額外加套件；產出檔提交進版本庫，建置時不需重新產生。
// 用法：corepack pnpm gen:icons
import { chromium } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const root = new URL('../', import.meta.url)
const source = await readFile(new URL('icons/icon.svg', root), 'utf8')

// 分頁用的 favicon 加上圓角；PNG 維持滿版方形，因為 iOS 與 Android 會自行裁切外形，自帶圓角會留下白邊。
const rounded = source.replace('<rect width="32" height="32" fill="#1f3a5c"/>', '<rect width="32" height="32" rx="7" fill="#1f3a5c"/>')
if (rounded === source) throw new Error('icons/icon.svg 找不到底色方塊，無法加上圓角')
const faviconPath = new URL('public/favicon.svg', root)
await writeFile(faviconPath, rounded)
console.log(`${fileURLToPath(faviconPath)}  SVG`)

const PNGS = [
  ['apple-touch-icon.png', 180],
  ['icon-192.png', 192],
  ['icon-512.png', 512],
]

const browser = await chromium.launch()
const page = await browser.newPage()
for (const [name, size] of PNGS) {
  await page.setViewportSize({ width: size, height: size })
  await page.setContent(
    `<html><body style="margin:0">${source.replace('<svg ', `<svg width="${size}" height="${size}" `)}</body></html>`,
  )
  const target = new URL(`public/${name}`, root)
  await page.screenshot({ path: fileURLToPath(target), clip: { x: 0, y: 0, width: size, height: size } })
  console.log(`${fileURLToPath(target)}  ${size}×${size}`)
}
await browser.close()
