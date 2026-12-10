import { describe, expect, it } from 'vitest'
import { DEFAULT_FILTERS, FILTERS_KEY, SEQUENCE_KEY, createDeviceListSession, type SessionStorageLike } from './deviceListSession'

function memoryStorage(initial: Record<string, string> = {}): SessionStorageLike & { data: Record<string, string> } {
  const data = { ...initial }
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => {
      data[key] = value
    },
    removeItem: (key) => {
      delete data[key]
    },
  }
}

const brokenStorage = {
  getItem: () => {
    throw new Error('SecurityError')
  },
  setItem: () => {
    throw new Error('SecurityError')
  },
  removeItem: () => {
    throw new Error('SecurityError')
  },
}

describe('篩選條件', () => {
  it('沒有紀錄時回傳預設值', () => {
    expect(createDeviceListSession(memoryStorage()).loadFilters()).toEqual(DEFAULT_FILTERS)
  })

  it('保存後可讀回', () => {
    const session = createDeviceListSession(memoryStorage())
    const filters = { ...DEFAULT_FILTERS, q: 'nas', category_id: 2, status: ['active' as const], location: '客廳' }
    session.saveFilters(filters)
    expect(session.loadFilters()).toEqual(filters)
  })

  it('清除後回到預設', () => {
    const storage = memoryStorage()
    const session = createDeviceListSession(storage)
    session.saveFilters({ ...DEFAULT_FILTERS, q: 'x' })
    session.clearFilters()
    expect(storage.data[FILTERS_KEY]).toBeUndefined()
    expect(session.loadFilters()).toEqual(DEFAULT_FILTERS)
  })

  it('損毀的 JSON 回預設值', () => {
    expect(createDeviceListSession(memoryStorage({ [FILTERS_KEY]: '{oops' })).loadFilters()).toEqual(DEFAULT_FILTERS)
  })

  it('型別不符的欄位丟棄、其他欄位保留', () => {
    const raw = JSON.stringify({ q: 3, category_id: '2', type_id: 5, status: ['active', 'bogus', 1], include_inactive: true })
    expect(createDeviceListSession(memoryStorage({ [FILTERS_KEY]: raw })).loadFilters()).toEqual({
      ...DEFAULT_FILTERS,
      type_id: 5,
      status: ['active'],
      include_inactive: true,
    })
  })

  it('storage 不可用時不拋錯', () => {
    const session = createDeviceListSession(brokenStorage)
    expect(() => session.saveFilters({ ...DEFAULT_FILTERS, q: 'x' })).not.toThrow()
    expect(() => session.clearFilters()).not.toThrow()
    expect(session.loadFilters()).toEqual(DEFAULT_FILTERS)
    expect(session.neighbors(1)).toBeNull()
  })

  it('沒有 storage（非瀏覽器環境）時也可用', () => {
    const session = createDeviceListSession(null)
    expect(session.loadFilters()).toEqual(DEFAULT_FILTERS)
    expect(session.neighbors(1)).toBeNull()
  })
})

describe('清單順序', () => {
  const session = createDeviceListSession(memoryStorage())
  session.saveSequence([10, 20, 30])

  it('第一台沒有上一台', () => {
    expect(session.neighbors(10)).toEqual({ index: 1, total: 3, prev: null, next: 20 })
  })

  it('中間的設備有前後', () => {
    expect(session.neighbors(20)).toEqual({ index: 2, total: 3, prev: 10, next: 30 })
  })

  it('最後一台沒有下一台', () => {
    expect(session.neighbors(30)).toEqual({ index: 3, total: 3, prev: 20, next: null })
  })

  it('不在結果中回傳 null', () => {
    expect(session.neighbors(99)).toBeNull()
  })

  it('移除設備後順序跟著更新', () => {
    const s = createDeviceListSession(memoryStorage())
    s.saveSequence([1, 2, 3])
    s.removeFromSequence(2)
    expect(s.neighbors(3)).toEqual({ index: 2, total: 2, prev: 1, next: null })
  })

  it('損毀的順序資料視為沒有紀錄', () => {
    const s = createDeviceListSession(memoryStorage({ [SEQUENCE_KEY]: '["a", 2]' }))
    expect(s.neighbors(2)).toBeNull()
  })
})
