import dagre from '@dagrejs/dagre'
import type { DeviceIconKey } from './deviceIcons'
import type { Arrows, Flow } from './serviceFlow'

export type GraphNodeIn = { id: string; kind: string; label: string; sublabel?: string | null; link: string; icon?: DeviceIconKey | null }
// kind：flow 為依序經過的轉送；deployment 為 Tunnel 部署在哪台主機（Connector），畫成虛線、不算轉送；
// proxy、publish、shared_network、gateway、scrape、dependency 為服務層關係，各有線型與圖例。
// id 由後端提供（服務關聯為關聯 id），同一對節點可以有多條連線。
// flow 是依賴圖的有效資料流向（相對原 source→target）；arrows 由 presentEdges 依檢視模式產生，省略為終點箭頭。
export type GraphEdgeIn = { id?: string; source: string; target: string; label?: string | null; kind?: string; flow?: Flow | null; arrows?: Arrows }

export type LaidOutNode = {
  id: string
  type: 'entity'
  position: { x: number; y: number }
  // height 為節點外框高度；sublabelLines 為副標分行結果（串接即原文），sublabel 保留原文供無障礙名稱與遮蔽使用
  data: { kind: string; label: string; sublabel: string | null; sublabelLines: string[]; height: number; link: string; icon: DeviceIconKey | null }
}

// offset：同方向平行邊的垂直偏移（px），0 表示不需偏移
export type LaidOutEdge = { id: string; source: string; target: string; label?: string; deployment: boolean; semantic: string; offset: number; arrows: Arrows }

// 平行邊之間的間距，讓多筆關聯的線與標籤不重疊
export const PARALLEL_GAP = 28

export const NODE_WIDTH = 190
// 節點最小高度（沒有副標或副標只有一行時）
export const NODE_HEIGHT = 56
// 節點盒模型，GraphView 的樣式與 SVG 匯出都依這組數值：寬 190、左右內距 10、上下內距 6、外框 1（左側色條 4）。
// 各列行高固定為整數 px，畫面與排版算出的高度才會一致
export const NODE_PADDING_X = 10
export const NODE_PADDING_Y = 6
export const NODE_BORDER = 1
export const NODE_STRIPE = 4
export const KIND_LINE = 16
export const LABEL_LINE = 17
export const SUB_LINE = 16
export const SUB_FONT_SIZE = 12
// 副標可用寬度：190 扣左右內距 20 與左右外框 5
export const SUB_WIDTH = NODE_WIDTH - NODE_PADDING_X * 2 - NODE_STRIPE - NODE_BORDER
// 連線標籤每字的估計寬度（12px 字、中英混排取寬）
const LABEL_CHAR_WIDTH = 8

// 文字寬度估計：全形（中日韓、全形符號）一字一個字級寬，其餘約 0.6 字級。沒有瀏覽器量測時（測試、匯出預設）使用
export function textWidth(text: string, fontSize: number): number {
  let width = 0
  for (const ch of text) width += /[⺀-￯]/.test(ch) ? fontSize : fontSize * 0.6
  return width
}

export type Measure = (text: string) => number

// 副標字級的估計寬度，作為未提供量寬函數時的預設
export const estimateSublabel: Measure = (text) => textWidth(text, SUB_FONT_SIZE)

// 瀏覽器以畫布量測副標文字（與 .sub 相同字級與字型）。量測結果快取；拿不到 2D context 時退回估計值
export function canvasMeasure(): Measure {
  const ctx = document.createElement('canvas').getContext('2d')
  if (!ctx) return estimateSublabel
  ctx.font = `${SUB_FONT_SIZE}px ${getComputedStyle(document.body).fontFamily}`
  const cache = new Map<string, number>()
  return (text) => {
    if (!cache.has(text)) cache.set(text, ctx.measureText(text).width)
    return cache.get(text)!
  }
}

// 手動換行與空行都佔用行高。每段優先在「、」之後換行，單項過長才逐字拆開。
export function wrapSublabel(text: string, measure: Measure, width = SUB_WIDTH): string[] {
  if (!text) return []
  const lines: string[] = []
  for (const paragraph of text.split(/\r\n|[\r\n]/)) {
    let line = ''
    for (const token of paragraph.split(/(?<=、)/)) {
      if (measure(line + token) <= width) {
        line += token
        continue
      }
      if (line) lines.push(line)
      line = ''
      for (const ch of token) {
        if (line && measure(line + ch) > width) {
          lines.push(line)
          line = ''
        }
        line += ch
      }
    }
    lines.push(line)
  }
  return lines
}

// 節點外框高度：種類、名稱與各行副標的行高加上下內距與外框，至少 NODE_HEIGHT
export function nodeHeight(subLines: number): number {
  return Math.max(NODE_HEIGHT, Math.ceil(NODE_PADDING_Y * 2 + NODE_BORDER * 2 + KIND_LINE + LABEL_LINE + SUB_LINE * subLines))
}

// 以 dagre 自動排版（由左到右的階層），轉成 Vue Flow 需要的節點與連線格式；節點保留詳細頁連結供點擊跳轉。
// 同方向的平行邊依序給對稱的偏移（例如兩條為 ±14px），由 GraphView 以彎曲路徑分開畫。
// 副標先依 measure 分行，逐節點以實際高度交給 dagre，同欄節點才會保持 nodesep 的間距；畫面與匯出需傳同一個 measure。
export function layoutGraph(nodes: GraphNodeIn[], edges: GraphEdgeIn[], measure: Measure = estimateSublabel): { nodes: LaidOutNode[]; edges: LaidOutEdge[] } {
  // multigraph：同一對節點的平行邊各自一條；連線標籤以估計寬度交給 dagre，層距會依最長標籤加寬，標籤不壓在節點上
  const g = new dagre.graphlib.Graph({ multigraph: true })
  g.setGraph({ rankdir: 'LR', nodesep: 24, ranksep: 70 })
  g.setDefaultEdgeLabel(() => ({}))
  const lines = new Map(nodes.map((n) => [n.id, n.sublabel ? wrapSublabel(n.sublabel, measure) : []]))
  const heights = new Map(nodes.map((n) => [n.id, nodeHeight(lines.get(n.id)!.length)]))
  for (const n of nodes) g.setNode(n.id, { width: NODE_WIDTH, height: heights.get(n.id)! })
  edges.forEach((e, i) => g.setEdge(e.source, e.target, { width: (e.label?.length ?? 0) * LABEL_CHAR_WIDTH, height: e.label ? 16 : 0 }, e.id ?? String(i)))
  dagre.layout(g)
  return {
    nodes: nodes.map((n) => {
      const p = g.node(n.id)
      const height = heights.get(n.id)!
      return {
        id: n.id,
        type: 'entity',
        position: { x: p.x - NODE_WIDTH / 2, y: p.y - height / 2 },
        data: { kind: n.kind, label: n.label, sublabel: n.sublabel ?? null, sublabelLines: lines.get(n.id)!, height, link: n.link, icon: n.icon ?? null },
      }
    }),
    edges: edges.map((e) => {
      const siblings = edges.filter((o) => o.source === e.source && o.target === e.target)
      const offset = siblings.length > 1 ? (siblings.indexOf(e) - (siblings.length - 1) / 2) * PARALLEL_GAP : 0
      const kind = e.kind ?? 'flow'
      // Connector 部署不是轉送，一律不畫箭頭
      const arrows = kind === 'deployment' ? 'none' : (e.arrows ?? 'end')
      return { id: e.id ?? `${e.source}->${e.target}`, source: e.source, target: e.target, label: e.label ?? undefined, deployment: kind === 'deployment', semantic: kind, offset, arrows }
    }),
  }
}
