import { execFile } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import type { AddressInfo } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'
import { ADMIN, ensureAdmin } from './helpers'

// 測試前置的建帳規則。以本機的假後端回應，不碰本套件共用的資料庫，也不會連到真正的外部部署。
const CASES = [
  { name: '本機空庫：建立一次管理員', external: false, setupRequired: true, setups: [ADMIN], error: null },
  { name: '本機已有管理員：不重複建立', external: false, setupRequired: false, setups: [], error: null },
  { name: '外部網址尚未設定：回報錯誤且不建帳', external: true, setupRequired: true, setups: [], error: /不會自動建立管理員/ },
  { name: '外部網址已有管理員：直接沿用', external: true, setupRequired: false, setups: [], error: null },
]

// 外部與否由環境變數決定，與實際執行時相同；每個案例後還原，不影響同一個 worker 的其他測試。
const originalBaseUrl = process.env.E2E_BASE_URL
test.afterEach(() => {
  if (originalBaseUrl === undefined) delete process.env.E2E_BASE_URL
  else process.env.E2E_BASE_URL = originalBaseUrl
})

for (const c of CASES) {
  test(c.name, async ({ playwright }) => {
    const setups: unknown[] = []
    const server = createServer(async (req, res) => {
      if (req.method === 'POST' && req.url === '/api/auth/setup') {
        let body = ''
        for await (const chunk of req) body += chunk
        setups.push(JSON.parse(body))
        res.statusCode = 201
      }
      res.setHeader('Content-Type', 'application/json')
      res.end(JSON.stringify({ setup_required: c.setupRequired, authenticated: false, username: null }))
    })
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const baseURL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`
    if (c.external) process.env.E2E_BASE_URL = baseURL
    else delete process.env.E2E_BASE_URL
    const request = await playwright.request.newContext({ baseURL })
    const result = ensureAdmin(request)
    if (c.error) await expect(result).rejects.toThrow(c.error)
    else await result
    expect(setups).toEqual(c.setups)
    await request.dispose()
    server.close()
  })
}

// 01 直接操作首次設定表單，不經過 ensureAdmin，上面的案例測不到它；因此以真正的 CLI 對假外部網址單跑 01。
// 假伺服器一律回錯，舊版沒有防護時也只會失敗，不會建帳。子程序指定外部網址，不會啟動後端或清空本套件的資料目錄；
// 輸出另放暫存目錄，避免蓋掉外層的測試結果。
test('外部網址：單跑 01 會跳過首次設定，不發出任何請求', async () => {
  test.setTimeout(60_000)
  const requests: string[] = []
  const server = createServer((req, res) => {
    requests.push(`${req.method} ${req.url}`)
    res.statusCode = 500
    res.end()
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const dir = mkdtempSync(path.join(tmpdir(), 'hearthindex-auth-skip-'))
  const reportFile = path.join(dir, 'report.json')
  try {
    // 必須非同步等待：假伺服器在同一個程序內，同步執行會讓它無法回應
    const exitCode = await new Promise<number | null>((resolve) => {
      const child = execFile(
        process.execPath,
        [createRequire(import.meta.url).resolve('@playwright/test/cli'), 'test', 'e2e/01-auth', '--reporter=json', `--output=${path.join(dir, 'results')}`],
        {
          cwd: fileURLToPath(new URL('..', import.meta.url)),
          env: { ...process.env, E2E_BASE_URL: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, PLAYWRIGHT_JSON_OUTPUT_FILE: reportFile },
          timeout: 45_000,
        },
        () => resolve(child.exitCode),
      )
    })
    const report = JSON.parse(readFileSync(reportFile, 'utf8')) as { suites: { specs: { title: string; tests: { status: string }[] }[] }[] }
    const results = report.suites.flatMap((s) => s.specs).map((s) => [s.title, ...s.tests.map((t) => t.status)])
    expect({ exitCode, results, requests }).toEqual({ exitCode: 0, results: [['首次設定 → 登出 → 登入', 'skipped']], requests: [] })
  } finally {
    server.closeAllConnections()
    server.close()
    rmSync(dir, { recursive: true, force: true })
  }
})
