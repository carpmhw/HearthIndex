import type { Schemas } from './api/client'

// 設備清單的篩選條件與結果順序只在本次瀏覽期間保留（sessionStorage）：
// 離開清單再回來會還原，關閉分頁後恢復預設，避免日後忘了還套著篩選而以為設備不見。
export const FILTERS_KEY = 'hearthindex.deviceList.filters'
export const SEQUENCE_KEY = 'hearthindex.deviceList.sequence'

type DeviceStatus = Schemas['DeviceOut']['status']

export type DeviceListFilters = {
  q: string
  category_id: number | null
  type_id: number | null
  status: DeviceStatus[]
  location: string | null
  include_inactive: boolean
}

export const DEFAULT_FILTERS: DeviceListFilters = {
  q: '',
  category_id: null,
  type_id: null,
  status: [],
  location: null,
  include_inactive: false,
}

const STATUSES: DeviceStatus[] = ['active', 'idle', 'retired', 'transferred']

export type SessionStorageLike = {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

export type Neighbors = { index: number; total: number; prev: number | null; next: number | null }

export type DeviceListSession = {
  loadFilters(): DeviceListFilters
  saveFilters(filters: DeviceListFilters): void
  clearFilters(): void
  saveSequence(ids: number[]): void
  removeFromSequence(id: number): void
  neighbors(id: number): Neighbors | null
}

// 讀寫 sessionStorage；存取失敗（隱私模式、停用）或內容不是 JSON 都視為沒有紀錄。
// 這是不可信資料的邊界，只在這裡捕捉例外，之後一律傳遞已檢查過型別的值。
export function createDeviceListSession(storage: SessionStorageLike | null): DeviceListSession {
  function readJson(key: string): unknown {
    try {
      const raw = storage?.getItem(key)
      return raw ? JSON.parse(raw) : null
    } catch {
      return null
    }
  }

  function write(key: string, value: unknown): void {
    try {
      storage?.setItem(key, JSON.stringify(value))
    } catch {
      // 無法保存只代表下次不會還原，不影響目前操作
    }
  }

  function readSequence(): number[] | null {
    const value = readJson(SEQUENCE_KEY)
    return Array.isArray(value) && value.every((v) => Number.isInteger(v)) ? (value as number[]) : null
  }

  return {
    // 逐欄檢查型別，不符的欄位用預設值，避免舊版或被竄改的資料讓清單查詢失敗。
    loadFilters() {
      const raw = readJson(FILTERS_KEY)
      if (typeof raw !== 'object' || raw === null) return { ...DEFAULT_FILTERS }
      const r = raw as Record<string, unknown>
      const intOrNull = (v: unknown) => (Number.isInteger(v) ? (v as number) : null)
      return {
        q: typeof r.q === 'string' ? r.q : '',
        category_id: intOrNull(r.category_id),
        type_id: intOrNull(r.type_id),
        status: Array.isArray(r.status) ? (r.status.filter((s) => STATUSES.includes(s as DeviceStatus)) as DeviceStatus[]) : [],
        location: typeof r.location === 'string' ? r.location : null,
        include_inactive: r.include_inactive === true,
      }
    },
    saveFilters(filters) {
      write(FILTERS_KEY, filters)
    },
    clearFilters() {
      try {
        storage?.removeItem(FILTERS_KEY)
      } catch {
        // 同 write：清除失敗不影響目前畫面
      }
    },
    saveSequence(ids) {
      write(SEQUENCE_KEY, ids)
    },
    removeFromSequence(id) {
      const ids = readSequence()
      if (ids) write(SEQUENCE_KEY, ids.filter((i) => i !== id))
    },
    // 依最近一次清單結果的順序找前後設備；不在結果中時回傳 null，頁面就不顯示位置與上一台／下一台。
    neighbors(id) {
      const ids = readSequence()
      const i = ids ? ids.indexOf(id) : -1
      if (!ids || i < 0) return null
      return { index: i + 1, total: ids.length, prev: ids[i - 1] ?? null, next: ids[i + 1] ?? null }
    },
  }
}

// 取得 sessionStorage；某些瀏覽器設定下光是存取屬性就會拋錯。
function browserSessionStorage(): SessionStorageLike | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export const deviceListSession: DeviceListSession = createDeviceListSession(
  typeof window === 'undefined' ? null : browserSessionStorage(),
)
