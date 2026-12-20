import type { Schemas } from '../api/client'
import type { DeviceIconKey } from './deviceIcons'
import { isoDateToTimestamp } from './format'

type DeviceIn = Schemas['DeviceIn']
type DeviceDetail = Schemas['DeviceDetailOut']

// 設備表單的狀態：文字欄位以空字串表示未填，日期為本地午夜時間戳，送出時由表單轉回 API 格式
export type DeviceFormState = {
  name: string
  type_id: number | null
  installed_in_id: number | null
  power_supply: DeviceIn['power_supply']
  power_source_id: number | null
  model: string
  serial_number: string
  serial_number_reason: DeviceIn['serial_number_reason']
  location: string
  status: DeviceIn['status']
  purchase_date: number | null
  purchase_date_precision: NonNullable<DeviceIn['purchase_date_precision']>
  purchase_date_unavailable: boolean
  purchase_source: string
  price: number | null
  warranty_expires_on: number | null
  confidence: NonNullable<DeviceIn['confidence']>
  attributes: Record<string, unknown>
  notes: string
  // null 表示跟隨類型圖示
  icon_override: DeviceIconKey | null
}

const NAME_MAX = 128

// 依設備詳情填好整張表單（編輯與複製共用）；每個欄位都給值，換設備時不殘留上一台的資料。
// 屬性另建副本，表單修改不會回寫到來源資料
export function deviceToForm(d: DeviceDetail): DeviceFormState {
  return {
    name: d.name,
    type_id: d.type_id,
    installed_in_id: d.installed_in?.id ?? null,
    power_supply: d.power_supply,
    power_source_id: d.power_source?.id ?? null,
    model: d.model ?? '',
    serial_number: d.serial_number ?? '',
    serial_number_reason: d.serial_number_reason,
    location: d.location ?? '',
    status: d.status,
    purchase_date: isoDateToTimestamp(d.purchase_date),
    purchase_date_precision: d.purchase_date_precision,
    purchase_date_unavailable: d.purchase_date_unavailable,
    purchase_source: d.purchase_source ?? '',
    price: d.price,
    warranty_expires_on: isoDateToTimestamp(d.warranty_expires_on),
    confidence: d.confidence,
    attributes: { ...d.attributes },
    notes: d.notes ?? '',
    icon_override: d.icon_override,
  }
}

// 複製設備的預填：沿用共用欄位，名稱改為建議編號（超過上限時留空讓使用者自訂），
// 個別設備才有的序號、缺值標記、狀態與可信度一律重設。只在預填時重設，送出時尊重使用者修改
export function duplicateForm(source: DeviceDetail, used: ReadonlySet<string>): DeviceFormState {
  return {
    ...deviceToForm(source),
    name: suggestDeviceName(source.name, used) ?? '',
    serial_number: '',
    serial_number_reason: null,
    purchase_date_unavailable: false,
    status: 'active',
    confidence: 'unknown',
  }
}

// 複製名稱建議：末尾連續半形數字加一並保留原位數（099 → 100 自然進位），沒有數字結尾時加 -02。
// 以 BigInt 計算，長尾碼不失真；依序跳過已用名稱（完整字串、區分大小寫）。
// 以碼點計長度，候選超過 128 字元回傳 null，不截斷原名
export function suggestDeviceName(name: string, used: ReadonlySet<string>): string | null {
  const digits = /[0-9]+$/.exec(name)?.[0]
  const prefix = digits ? name.slice(0, -digits.length) : `${name}-`
  const width = digits?.length ?? 2
  let n = digits ? BigInt(digits) + 1n : 2n
  for (;;) {
    const candidate = prefix + n.toString().padStart(width, '0')
    // 編號只會越來越長，第一次超過上限後不必再試
    if ([...candidate].length > NAME_MAX) return null
    if (!used.has(candidate)) return candidate
    n += 1n
  }
}
