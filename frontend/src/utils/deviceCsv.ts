import type { Schemas } from '../api/client'
import { POWER_SUPPLY_LABELS, STATUS_LABELS } from './format'

export type CsvDevice = Pick<Schemas['DeviceOut'], 'id' | 'name' | 'type_name' | 'location' | 'status' | 'power_supply' | 'is_physical'>

const HEADER = ['設備 ID', '名稱', '類型', '位置', '狀態', '供電方式']

// 單一儲存格。名稱、類型與位置可由使用者自由輸入，開頭若是試算表的公式字元就加單引號，
// 避免開檔時被執行；含分隔、引號或換行時再依 CSV 規則加引號。
function cell(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe
}

// 所選設備的核對清單，順序與畫面相同；開頭的 BOM 讓 Excel 以 UTF-8 開啟中文。
// 只供核對，不能匯回系統；完整備份仍使用既有的全量匯出。
export function deviceCsv(devices: CsvDevice[]): string {
  const rows = devices.map((d) => [
    String(d.id),
    d.name,
    d.type_name,
    d.location ?? '',
    STATUS_LABELS[d.status],
    d.is_physical ? POWER_SUPPLY_LABELS[d.power_supply] : '跟隨宿主',
  ])
  return '\uFEFF' + [HEADER, ...rows].map((row) => row.map(cell).join(',') + '\r\n').join('')
}
