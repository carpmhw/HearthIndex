// 列舉值的顯示文字集中在此，所有頁面用同一套用語。

import type { Schemas } from '../api/client'

export const STATUS_LABELS: Record<string, string> = {
  active: '使用中',
  idle: '閒置',
  retired: '已淘汰',
  transferred: '已轉出',
}

export const CONFIDENCE_LABELS: Record<string, string> = {
  confirmed: '已確認',
  estimated: '推估',
  unknown: '不詳',
}

export const POWER_SUPPLY_LABELS: Record<string, string> = {
  ups: 'UPS',
  mains: '市電',
  battery: '電池',
  unknown: '不詳',
}

export const PRECISION_LABELS: Record<string, string> = {
  day: '日',
  month: '月',
  year: '年',
  unknown: '不詳',
}

export const CONNECTION_LABELS: Record<string, string> = {
  wired: '有線',
  '2.4g': '2.4G',
  '5g': '5G',
  '6g': '6G',
}

export const IP_KIND_LABELS: Record<string, string> = {
  dhcp_reservation: 'DHCP 保留',
  static: '靜態',
}

export const MISSING_LABELS: Record<string, string> = {
  confidence: '資料待確認',
  serial_number: '缺少序號',
  purchase_date: '缺少購買日',
}

export const FIELD_TYPE_LABELS: Record<string, string> = {
  text: '文字',
  number: '數字',
  date: '日期',
  boolean: '是非',
  select: '單選',
}

// 把列舉值對照表轉成 Naive UI 選單選項。
export function toOptions(labels: Record<string, string>): { label: string; value: string }[] {
  return Object.entries(labels).map(([value, label]) => ({ label, value }))
}

// 依精確度只顯示到確定的程度，例如精確度為年時顯示「2019 年」而不是 2019-01-01。
export function formatPurchaseDate(value: string | null | undefined, precision: string): string {
  if (!value || precision === 'unknown') return '不詳'
  const [year, month, day] = value.split('-').map(Number)
  if (precision === 'year') return `${year} 年`
  if (precision === 'month') return `${year} 年 ${month} 月`
  return `${year} 年 ${month} 月 ${day} 日`
}

// 把 Naive UI 日期元件的時間戳轉成 YYYY-MM-DD（以本地時區解讀，避免跨日偏移）。
export function timestampToIsoDate(ts: number | null): string | null {
  if (ts === null) return null
  const d = new Date(ts)
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}

// YYYY-MM-DD 轉成本地時區午夜的時間戳，供日期元件顯示。
export function isoDateToTimestamp(value: string | null | undefined): number | null {
  if (!value) return null
  const [y, m, d] = value.split('-').map(Number)
  return new Date(y, m - 1, d).getTime()
}

export const PRESENCE_LABELS: Record<string, string> = {
  online: '在線',
  offline: '離線',
  unknown: '未知',
}

export const RENEWAL_KIND_LABELS: Record<string, string> = {
  domain: '網域',
  vps: 'VPS',
  certificate: '憑證',
  subscription: '訂閱',
}

export const NOTIFY_STATUS_LABELS: Record<string, string> = {
  pending: '待發送',
  sent: '已發送',
  failed: '失敗',
  unconfigured: '管道未設定',
}

export const ACTIVITY_LABELS: Record<string, string> = {
  device: '新增設備',
  nginx: 'Nginx 設定版本',
  tunnel: 'Tunnel 設定版本',
}

export const SCAN_TRIGGER_LABELS: Record<string, string> = {
  manual: '手動',
  schedule: '排程',
}

// 剩餘天數的白話描述（與後端通知用語一致）。
export function describeDays(days: number): string {
  if (days > 0) return `剩 ${days} 天`
  if (days === 0) return '今天到期'
  return `已過期 ${-days} 天`
}

// 顯示日期時間（本地時區，到分鐘）。
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('zh-TW', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export const DEPLOY_LABELS: Record<string, string> = { docker: 'Docker', system: '系統服務' }

// 服務存取摘要：由已確認的存取路徑推導；「未設定」不代表不對外
export const ACCESS_SCOPE_LABELS: Record<string, string> = {
  none: '未設定存取網址',
  internal: '僅內網',
  external: '僅外網',
  both: '內外網皆可',
}

// 服務清單的範圍篩選：「外網可達」包含僅外網與內外網皆可
export const SCOPE_FILTER_LABELS: Record<string, string> = {
  unset: '未設定',
  internal: '內網可達',
  external: '外網可達',
  both: '內外網皆可',
}

// 連線方式篩選：「經 Nginx」「經 Tunnel」都包含 Tunnel + Nginx
export const VIA_LABELS: Record<string, string> = { direct: '直接連線', nginx: '經 Nginx', tunnel: '經 Tunnel' }

export const ROUTE_SCOPE_LABELS: Record<string, string> = { internal: '內網', external: '外網' }

export const ROUTE_METHOD_LABELS: Record<string, string> = {
  direct: '直接連線',
  nginx: 'Nginx',
  tunnel: 'Tunnel',
  tunnel_nginx: 'Tunnel + Nginx',
}

export const DNS_LABELS: Record<string, string> = { cloudflare: 'Cloudflare', internal: '內部 DNS', other: '其他', unknown: '不詳' }

export const PROXY_LABELS: Record<string, string> = { proxied: '橘雲（Proxy）', dns_only: '灰雲（僅 DNS）' }

export const REVIEW_REASON_LABELS: Record<string, string> = {
  conflict: '手選服務與 Nginx 規則不一致',
  missing_url: '宣告對外但沒有網址',
  unparsable: '網址無法解析',
}

export const SSL_LABELS: Record<string, string> = {
  none: '無',
  letsencrypt: "Let's Encrypt",
  cloudflare_origin: 'Cloudflare Origin',
  self_signed: '自簽',
  other: '其他',
}

export const TUNNEL_CONFIG_LABELS: Record<string, string> = { dashboard: 'Cloudflare Dashboard', config_yml: '本機 config.yml' }

export const ADDRESS_STATUS_LABELS: Record<string, string> = {
  anomaly: '異常',
  assigned: '已配置',
  unregistered: '未登記佔用',
  free: '可用',
}

// 檔案大小的白話顯示。
export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export const TRANSPORT_LABELS: Record<string, string> = { tcp: 'TCP', udp: 'UDP', unspecified: '未指定' }

export const APP_PROTOCOL_LABELS: Record<string, string> = {
  http: 'HTTP',
  https: 'HTTPS',
  ssh: 'SSH',
  dns: 'DNS',
  other: '其他',
  unspecified: '未指定',
}

type PortLike = Pick<Schemas['ServicePortOut'], 'purpose' | 'host_port' | 'container_port' | 'transport'>

// 連接埠的精簡寫法，與後端關聯圖一致：主機埠（有容器映射時「主機→容器」）、純容器埠加「容器」，
// 傳輸協定有指定才標示。用在清單、明細、設備頁與選埠選單。
export function portText(port: PortLike): string {
  const base =
    port.host_port === null ? `容器 ${port.container_port}` : port.container_port === null ? `${port.host_port}` : `${port.host_port}→${port.container_port}`
  return port.transport === 'unspecified' ? base : `${base}/${port.transport.toUpperCase()}`
}

// 加上用途的連接埠名稱；多埠服務在選單與入口旁以此辨識是哪一個埠
export function portLabel(port: PortLike): string {
  return port.purpose ? `${port.purpose} ${portText(port)}` : portText(port)
}

export const NETWORK_MODE_LABELS: Record<string, string> = {
  bridge: 'Bridge',
  host: 'Host',
  custom: '自訂網路',
  service: '共用服務網路（service:）',
  container: '共用容器網路（container:）',
  none: 'None（無網路）',
}

// 以 Compose 的寫法呈現網路設定，讓 service: 與 container: 的差別一眼可見；未指定時回傳 null
export function networkSyntax(mode: string | null, name: string | null, target: string | null): string | null {
  if (mode === null) return null
  if (mode === 'custom') return `networks: [${name}]`
  if (mode === 'service' || mode === 'container') return `network_mode: ${mode}:${target}`
  return `network_mode: ${mode}`
}
