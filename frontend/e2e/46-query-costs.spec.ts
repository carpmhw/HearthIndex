import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { Page, Response } from '@playwright/test'
import { expect, test } from './fixtures'
import { usesFixtures } from './helpers'

// 首頁、設備清單與服務清單的載入成本。每種規模各自啟動後端並使用暫存目錄中的固定快照
// （backend/tests/query_costs.py），不讀寫一般 E2E 的資料庫。
// 一般執行只以小型快照各量一次，確認量測本身可用；QUERY_COSTS=full 才跑兩種規模、預熱 5 次量測 30 次，
// 並輸出 test-results/query-costs.json（可用 QUERY_COSTS_OUT 改位置）。時間受主機負載影響，只記錄、不作為通過條件。
const FULL = process.env.QUERY_COSTS === 'full'
const WARMUP = FULL ? 5 : 0
const RUNS = FULL ? 30 : 1
const OUT = path.resolve(process.env.QUERY_COSTS_OUT ?? 'test-results/query-costs.json')
const BACKEND = fileURLToPath(new URL('../../backend', import.meta.url))
const DIST = fileURLToPath(new URL('../dist', import.meta.url))
const BASE_PORT = Number(process.env.E2E_PORT ?? 8765)

const DATASETS = [
  { name: 'small', devices: 20, services: 40, port: BASE_PORT + 1 },
  { name: 'large', devices: 500, services: 1000, port: BASE_PORT + 2 },
].filter((d) => FULL || d.name === 'small')

// 量測起點為瀏覽器開始導覽，終點為主要內容出現且可操作：首頁是四個摘要數字都已載入，清單是第一筆連結已顯示
const PAGES = [
  { name: 'home', path: '/', ready: () => {
    const values = [...document.querySelectorAll('[data-testid="home-summary"] .value')]
    return values.length === 4 && values.every((v) => /^\d+$/.test(v.textContent!.trim()))
  } },
  { name: 'devices', path: '/devices', ready: () => !!document.querySelector('[data-testid="device-table"] tbody a') },
  { name: 'services', path: '/services', ready: () => !!document.querySelector('[data-testid="service-list"] a') },
]

type Cost = { requests: number; sql: number; bytes: number }
type Sample = { ms: number; total: Cost; byPath: Record<string, Cost> }

// 載入一次頁面：可操作時間取自頁面自己的時鐘；接著等背景請求結束，累計全部 API 的 SQL 數與未壓縮 JSON 大小
async function measure(page: Page, target: (typeof PAGES)[number]): Promise<Sample> {
  const total: Cost = { requests: 0, sql: 0, bytes: 0 }
  const byPath: Record<string, Cost> = {}
  const pending: Promise<void>[] = []
  const listener = (response: Response) => {
    const url = new URL(response.url())
    if (!url.pathname.startsWith('/api/')) return
    pending.push(
      response.allHeaders().then((headers) => {
        for (const cost of [total, (byPath[url.pathname] ??= { requests: 0, sql: 0, bytes: 0 })]) {
          cost.requests++
          cost.sql += Number(headers['x-sql-count'])
          cost.bytes += Number(headers['content-length'])
        }
      }),
    )
  }
  page.on('response', listener)
  await page.goto(target.path, { waitUntil: 'commit' })
  await page.waitForFunction(target.ready, undefined, { polling: 'raf' })
  const ms = await page.evaluate(() => performance.now())
  await page.waitForLoadState('networkidle')
  page.off('response', listener)
  await Promise.all(pending)
  return { ms, total, byPath }
}

// 最近名次法的百分位數
function percentile(values: number[], p: number): number {
  const sorted = [...values].sort((a, b) => a - b)
  return Math.round(sorted[Math.ceil((p / 100) * sorted.length) - 1])
}

// 確認埠沒有人使用，被占用時直接失敗。只靠健康檢查會把占用者當成量測後端，前置還會在上面建立管理員
function ensurePortFree(port: number): Promise<void> {
  return new Promise((resolve, reject) => {
    const probe = createServer()
    probe.once('error', reject)
    probe.listen(port, '127.0.0.1', () => probe.close(() => resolve()))
  })
}

const report: Record<string, unknown> = {}

for (const data of DATASETS) {
  test.describe(`${data.devices} 台設備、${data.services} 個服務`, () => {
    // 前置與登入都改用這個快照的後端
    test.use({ baseURL: `http://127.0.0.1:${data.port}` })
    let dir: string
    let server: ChildProcess | undefined
    let exited: Promise<unknown>
    let snapshot: string

    test.beforeAll(async () => {
      test.skip(!usesFixtures, '只量測本機快照')
      test.setTimeout(120_000)
      await ensurePortFree(data.port)
      dir = mkdtempSync(path.join(tmpdir(), 'hearthindex-costs-'))
      const db = path.join(dir, 'bench.db')
      snapshot = execFileSync('uv', ['--directory', BACKEND, 'run', 'python', '-m', 'tests.query_costs', db, String(data.devices), String(data.services)], { encoding: 'utf8' }).trim()
      server = spawn(
        'uv',
        ['--directory', BACKEND, 'run', 'uvicorn', 'tests.query_costs:create_bench_app', '--factory', '--host', '127.0.0.1', '--port', String(data.port), '--log-level', 'warning'],
        { env: { ...process.env, HEARTHINDEX_DATABASE_PATH: db, HEARTHINDEX_STATIC_DIR: DIST }, stdio: 'inherit' },
      )
      // 啟動當下就登記，程序提早結束時收尾才不會一直等
      exited = new Promise((resolve) => server!.once('exit', resolve))
      await expect.poll(() => fetch(`http://127.0.0.1:${data.port}/api/health`).then((r) => r.ok, () => false), { timeout: 30_000 }).toBe(true)
    })

    test.afterAll(async () => {
      if (server) {
        server.kill()
        await exited
      }
      if (dir) rmSync(dir, { recursive: true, force: true })
    })

    test('三頁的 SQL、請求數、大小與可操作時間', async ({ page }) => {
      test.setTimeout(FULL ? 1_800_000 : 60_000)
      // 登入後的首頁仍在讀取，先等它結束，否則會算進第一次量測
      await page.waitForLoadState('networkidle')
      const pages: Record<string, unknown> = {}
      for (const target of PAGES) {
        const samples: Sample[] = []
        for (let i = 0; i < WARMUP + RUNS; i++) samples.push(await measure(page, target))
        const measured = samples.slice(WARMUP)
        const times = measured.map((s) => s.ms)
        // session 每分鐘延長一次會讓偶爾一次多出寫入，與清單無關；以 SQL 最少的一次為代表
        const typical = measured.reduce((a, b) => (b.total.sql < a.total.sql ? b : a))
        // 請求數與大小由固定快照決定，不該隨重跑改變
        for (const s of measured) expect([s.total.requests, s.total.bytes]).toEqual([typical.total.requests, typical.total.bytes])
        expect(typical.total.sql).toBeGreaterThan(0)
        pages[target.name] = { ...typical.total, p50: percentile(times, 50), p95: percentile(times, 95), byPath: typical.byPath }
      }
      report[data.name] = { devices: data.devices, services: data.services, snapshot, warmup: WARMUP, runs: RUNS, pages }
      mkdirSync(path.dirname(OUT), { recursive: true })
      writeFileSync(OUT, JSON.stringify(report, null, 2))
    })
  })
}
