import { describe, expect, it } from 'vitest'
import { APPEARANCE_KEY, SIDEBAR_KEY, createPreferences, type MediaLike, type StorageLike } from './preferences'

function memoryStorage(initial: Record<string, string> = {}): StorageLike & { data: Record<string, string> } {
  const data = { ...initial }
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => {
      data[key] = value
    },
  }
}

function fakeMedia(matches: boolean): MediaLike & { flip: (value: boolean) => void } {
  const listeners: ((event: { matches: boolean }) => void)[] = []
  const media = {
    matches,
    addEventListener: (_: 'change', listener: (event: { matches: boolean }) => void) => listeners.push(listener),
    flip(value: boolean) {
      media.matches = value
      for (const listener of listeners) listener({ matches: value })
    },
  }
  return media
}

const brokenStorage: StorageLike = {
  getItem: () => {
    throw new Error('SecurityError')
  },
  setItem: () => {
    throw new Error('QuotaExceededError')
  },
}

describe('外觀偏好', () => {
  it('預設跟隨系統', () => {
    const prefs = createPreferences(memoryStorage(), fakeMedia(true))
    expect(prefs.appearance.value).toBe('system')
    expect(prefs.resolved.value).toBe('dark')
  })

  it('保存選擇並在下次讀回', () => {
    const storage = memoryStorage()
    createPreferences(storage, fakeMedia(false)).setAppearance('dark')
    expect(storage.data[APPEARANCE_KEY]).toBe('dark')
    const again = createPreferences(storage, fakeMedia(false))
    expect(again.appearance.value).toBe('dark')
    expect(again.resolved.value).toBe('dark')
  })

  it('無效的保存值退回預設', () => {
    const prefs = createPreferences(memoryStorage({ [APPEARANCE_KEY]: 'purple' }), fakeMedia(false))
    expect(prefs.appearance.value).toBe('system')
  })

  it('儲存失敗時退回預設且不拋錯', () => {
    const prefs = createPreferences(brokenStorage, fakeMedia(false))
    expect(prefs.appearance.value).toBe('system')
    expect(() => prefs.setAppearance('dark')).not.toThrow()
    expect(prefs.resolved.value).toBe('dark')
  })

  it('跟隨系統時隨系統即時切換，固定外觀時不受影響', () => {
    const media = fakeMedia(false)
    const prefs = createPreferences(memoryStorage(), media)
    expect(prefs.resolved.value).toBe('light')
    media.flip(true)
    expect(prefs.resolved.value).toBe('dark')
    prefs.setAppearance('light')
    media.flip(false)
    media.flip(true)
    expect(prefs.resolved.value).toBe('light')
  })

  it('沒有系統偏好資訊時視為淺色', () => {
    expect(createPreferences(memoryStorage(), null).resolved.value).toBe('light')
  })

  it('依序循環：淺色 → 跟隨系統 → 深色 → 淺色', () => {
    const prefs = createPreferences(memoryStorage({ [APPEARANCE_KEY]: 'light' }), fakeMedia(false))
    const seen = [prefs.appearance.value]
    for (let i = 0; i < 3; i++) {
      prefs.cycleAppearance()
      seen.push(prefs.appearance.value)
    }
    expect(seen).toEqual(['light', 'system', 'dark', 'light'])
  })
})

describe('側欄狀態', () => {
  it('預設展開，切換後保存並讀回', () => {
    const storage = memoryStorage()
    const prefs = createPreferences(storage, null)
    expect(prefs.sidebar.value).toBe('expanded')
    prefs.setSidebar('collapsed')
    expect(storage.data[SIDEBAR_KEY]).toBe('collapsed')
    expect(createPreferences(storage, null).sidebar.value).toBe('collapsed')
  })

  it('沒有可用的儲存時仍可切換', () => {
    const prefs = createPreferences(null, null)
    prefs.setSidebar('collapsed')
    expect(prefs.sidebar.value).toBe('collapsed')
  })
})
