import { describe, expect, it } from 'vitest'
import type { Schemas } from '../api/client'
import { duplicateForm, suggestDeviceName } from './deviceDuplication'
import { isoDateToTimestamp } from './format'

describe('suggestDeviceName', () => {
  const none = new Set<string>()

  it('無數字結尾時從 -02 起算', () => {
    expect(suggestDeviceName('NAS', none)).toBe('NAS-02')
  })

  it('末尾數字加一並保留位數，滿位時進位', () => {
    expect(suggestDeviceName('VM-009', none)).toBe('VM-010')
    expect(suggestDeviceName('HDD-99', none)).toBe('HDD-100')
    expect(suggestDeviceName('客廳插座1', none)).toBe('客廳插座2')
    expect(suggestDeviceName('機櫃-08', none)).toBe('機櫃-09')
  })

  it('超長尾碼不經浮點數', () => {
    expect(suggestDeviceName('SN-99999999999999999999', none)).toBe('SN-100000000000000000000')
    expect(suggestDeviceName('X0000000000000000000000001', none)).toBe('X0000000000000000000000002')
  })

  it('跳過已用名稱（完整字串、區分大小寫）', () => {
    expect(suggestDeviceName('NAS', new Set(['NAS-02', 'NAS-03']))).toBe('NAS-04')
    expect(suggestDeviceName('NAS', new Set(['nas-02']))).toBe('NAS-02')
    expect(suggestDeviceName('VM-009', new Set(['VM-010', 'VM-011']))).toBe('VM-012')
  })

  it('只認半形數字', () => {
    expect(suggestDeviceName('插座１', none)).toBe('插座１-02')
  })

  it('以碼點計算 128 字元上限，超過時回傳 null', () => {
    expect(suggestDeviceName('a'.repeat(125), none)).toBe(`${'a'.repeat(125)}-02`)
    expect(suggestDeviceName('a'.repeat(126), none)).toBeNull()
    expect(suggestDeviceName('a'.repeat(128), none)).toBeNull()
    expect(suggestDeviceName(`${'a'.repeat(126)}99`, none)).toBeNull()
    // 中文與表情符號各算一個字元
    expect(suggestDeviceName('😀'.repeat(125), none)).toBe(`${'😀'.repeat(125)}-02`)
  })
})

const base: Schemas['DeviceDetailOut'] = {
  id: 7,
  name: 'HDD-99',
  type_id: 3,
  type_name: '硬碟',
  category_id: 1,
  category_name: '元件',
  is_physical: true,
  installed_in: { id: 1, name: 'NAS' },
  power_supply: 'ups',
  power_source: { id: 2, name: 'UPS-1' },
  model: 'WD Red 8TB',
  serial_number: 'SN-OLD',
  serial_number_reason: null,
  location: '書房',
  status: 'retired',
  purchase_date: '2025-03-01',
  purchase_date_precision: 'month',
  purchase_date_unavailable: false,
  purchase_source: '電商',
  price: 0,
  warranty_expires_on: '2028-03-31',
  confidence: 'confirmed',
  attributes: { capacity_gb: 8000, smart_ok: false, slot: 0 },
  last_seen_at: null,
  notes: '同批',
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
  interfaces: [],
  online_status: 'unknown',
  missing: [],
  icon: 'hdd',
  icon_override: 'ssd',
  parent_chain: [{ id: 1, name: 'NAS' }],
  inherited_power: null,
  children: [],
  powered_devices: [],
  renewals: [],
}

describe('duplicateForm', () => {
  it('保留共用欄位：月精度、價格 0、false 屬性、圖示覆寫與關聯', () => {
    const form = duplicateForm(base, new Set(['HDD-99']))
    expect(form).toMatchObject({
      name: 'HDD-100',
      type_id: 3,
      installed_in_id: 1,
      power_supply: 'ups',
      power_source_id: 2,
      model: 'WD Red 8TB',
      location: '書房',
      purchase_date: isoDateToTimestamp('2025-03-01'),
      purchase_date_precision: 'month',
      purchase_source: '電商',
      price: 0,
      warranty_expires_on: isoDateToTimestamp('2028-03-31'),
      attributes: { capacity_gb: 8000, smart_ok: false, slot: 0 },
      notes: '同批',
      icon_override: 'ssd',
    })
  })

  it('跟隨類型圖示的來源維持跟隨', () => {
    expect(duplicateForm({ ...base, icon_override: null }, new Set()).icon_override).toBeNull()
  })

  it('清除序號、缺值標記，狀態回使用中、可信度回不詳', () => {
    const source = { ...base, serial_number: null, serial_number_reason: 'none' as const, purchase_date: null, purchase_date_precision: 'unknown' as const, purchase_date_unavailable: true }
    const form = duplicateForm(source, new Set())
    expect(form).toMatchObject({
      serial_number: '',
      serial_number_reason: null,
      purchase_date: null,
      purchase_date_precision: 'unknown',
      purchase_date_unavailable: false,
      status: 'active',
      confidence: 'unknown',
    })
  })

  it('名稱建議超過上限時名稱留空，其他預填照常', () => {
    const form = duplicateForm({ ...base, name: 'a'.repeat(128) }, new Set())
    expect(form.name).toBe('')
    expect(form.model).toBe('WD Red 8TB')
  })

  it('屬性是獨立副本，不修改來源', () => {
    const before = JSON.stringify(base)
    const form = duplicateForm(base, new Set())
    form.attributes.capacity_gb = 4000
    expect(JSON.stringify(base)).toBe(before)
  })
})
