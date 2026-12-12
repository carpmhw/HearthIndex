import type { Schemas } from './api/client'
import type { Neighbors, SessionStorageLike } from './deviceListSession'

// 服務清單的篩選條件與最近一次成功查詢的結果順序，只在本次瀏覽分頁保留（sessionStorage）：
// 用 localStorage 會讓另一個分頁的篩選互相污染；關閉分頁後恢復預設，避免忘了還套著篩選。
// 兩份資料都帶版本號，日後篩選欄位改版（例如替換對外方式）時舊格式整份忽略，不會被誤讀。
export const SERVICE_FILTERS_KEY = 'hearthindex.serviceList.filters'
export const SERVICE_SEQUENCE_KEY = 'hearthindex.serviceList.sequence'
const VERSION = 1

type Service = Schemas['ServiceOut']

export type ServiceListFilters = {
  q: string
  host_device_id: number | null
  deploy_method: Service['deploy_method'] | null
  exposure: Service['exposure'] | null
}

export const DEFAULT_SERVICE_FILTERS: ServiceListFilters = { q: '', host_device_id: null, deploy_method: null, exposure: null }

const DEPLOY_METHODS: Service['deploy_method'][] = ['docker', 'system']
const EXPOSURES: Service['exposure'][] = ['none', 'tunnel', 'direct_port']

export type ServiceListSession = {
  loadFilters(): ServiceListFilters
  saveFilters(filters: ServiceListFilters): void
  clear(): void
  saveSequence(ids: number[]): void
  removeFromSequence(id: number): void
  neighbors(id: number): Neighbors | null
}

// sessionStorage 是不可信資料的邊界：存取失敗（停用、隱私模式）或內容損壞都視為沒有紀錄，
// 只在這裡捕捉例外並逐欄檢查，頁面拿到的一律是已確定型別的值。
export function createServiceListSession(storage: SessionStorageLike | null): ServiceListSession {
  function read(key: string): Record<string, unknown> | null {
    try {
      const raw = storage?.getItem(key)
      const value: unknown = raw ? JSON.parse(raw) : null
      return typeof value === 'object' && value !== null && (value as Record<string, unknown>).v === VERSION ? (value as Record<string, unknown>) : null
    } catch {
      return null
    }
  }

  function write(key: string, value: object): void {
    try {
      storage?.setItem(key, JSON.stringify({ v: VERSION, ...value }))
    } catch {
      // 無法保存只代表下次不會還原，不影響目前操作
    }
  }

  function readSequence(): number[] | null {
    const ids = read(SERVICE_SEQUENCE_KEY)?.ids
    return Array.isArray(ids) && ids.every((v) => Number.isInteger(v)) ? (ids as number[]) : null
  }

  return {
    // 不符的欄位各自退回預設，其餘仍還原，避免一個壞欄位讓整組條件消失或讓查詢失敗
    loadFilters() {
      const r = read(SERVICE_FILTERS_KEY)
      if (!r) return { ...DEFAULT_SERVICE_FILTERS }
      return {
        q: typeof r.q === 'string' ? r.q : '',
        host_device_id: Number.isInteger(r.host_device_id) ? (r.host_device_id as number) : null,
        deploy_method: DEPLOY_METHODS.includes(r.deploy_method as Service['deploy_method']) ? (r.deploy_method as Service['deploy_method']) : null,
        exposure: EXPOSURES.includes(r.exposure as Service['exposure']) ? (r.exposure as Service['exposure']) : null,
      }
    },
    saveFilters(filters) {
      write(SERVICE_FILTERS_KEY, filters)
    },
    // 清除篩選時舊順序也一併失效：它對應的是舊條件，留著會在明細顯示與清單不符的位置
    clear() {
      try {
        storage?.removeItem(SERVICE_FILTERS_KEY)
        storage?.removeItem(SERVICE_SEQUENCE_KEY)
      } catch {
        // 同 write：清除失敗不影響目前畫面
      }
    },
    saveSequence(ids) {
      write(SERVICE_SEQUENCE_KEY, { ids })
    },
    removeFromSequence(id) {
      const ids = readSequence()
      if (ids) write(SERVICE_SEQUENCE_KEY, { ids: ids.filter((i) => i !== id) })
    },
    // 依最近結果的順序找前後筆；不在結果中回傳 null，明細就只顯示回到清單，不顯示失真的位置
    neighbors(id) {
      const ids = readSequence()
      const i = ids ? ids.indexOf(id) : -1
      if (!ids || i < 0) return null
      return { index: i + 1, total: ids.length, prev: ids[i - 1] ?? null, next: ids[i + 1] ?? null }
    },
  }
}

// 取得 sessionStorage；某些瀏覽器設定下光是存取屬性就會拋錯
function browserSessionStorage(): SessionStorageLike | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export const serviceListSession: ServiceListSession = createServiceListSession(typeof window === 'undefined' ? null : browserSessionStorage())
