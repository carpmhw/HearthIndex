import { describe, expect, it } from 'vitest'
import { DEVICE_ICONS, DEVICE_ICON_KEYS } from './deviceIcons'

// 與後端 app/icons.py 的 DeviceIcon 順序一致；後端增刪代號時這裡與型別檢查都要跟著改。
const BACKEND_ORDER = [
  'router', 'switch', 'access_point', 'board', 'rack', 'nas', 'server', 'desktop', 'hypervisor', 'vm', 'container',
  'hdd', 'ssd', 'memory', 'ups', 'cloud', 'phone', 'smart_home', 'tv', 'tablet', 'laptop', 'game', 'speaker',
  'camera', 'doorbell', 'plug', 'bulb', 'sensor', 'printer', 'watch', 'headphones', 'streamer', 'generic',
]

describe('DEVICE_ICONS', () => {
  it('每個代號都有元件與名稱', () => {
    for (const key of DEVICE_ICON_KEYS) {
      expect(DEVICE_ICONS[key].component, key).toBeTruthy()
      expect(DEVICE_ICONS[key].label, key).not.toBe('')
    }
  })

  it('代號與順序和後端一致', () => {
    expect(DEVICE_ICON_KEYS).toEqual(BACKEND_ORDER)
  })

  it('名稱不重複，選擇器上可區分', () => {
    const labels = DEVICE_ICON_KEYS.map((k) => DEVICE_ICONS[k].label)
    expect(new Set(labels).size).toBe(labels.length)
  })
})
