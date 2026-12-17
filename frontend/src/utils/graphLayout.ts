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
  data: { kind: string; label: string; sublabel: string | null; link: string; icon: DeviceIconKey | null }
}

// offset：同方向平行邊的垂直偏移（px），0 表示不需偏移
export type LaidOutEdge = { id: string; source: string; target: string; label?: string; deployment: boolean; semantic: string; offset: number; arrows: Arrows }

// 平行邊之間的間距，讓多筆關聯的線與標籤不重疊
export const PARALLEL_GAP = 28

export const NODE_WIDTH = 190
export const NODE_HEIGHT = 56
// 連線標籤每字的估計寬度（12px 字、中英混排取寬）
const LABEL_CHAR_WIDTH = 8

// 以 dagre 自動排版（由左到右的階層），轉成 Vue Flow 需要的節點與連線格式；節點保留詳細頁連結供點擊跳轉。
// 同方向的平行邊依序給對稱的偏移（例如兩條為 ±14px），由 GraphView 以彎曲路徑分開畫。
export function layoutGraph(nodes: GraphNodeIn[], edges: GraphEdgeIn[]): { nodes: LaidOutNode[]; edges: LaidOutEdge[] } {
  // multigraph：同一對節點的平行邊各自一條；連線標籤以估計寬度交給 dagre，層距會依最長標籤加寬，標籤不壓在節點上
  const g = new dagre.graphlib.Graph({ multigraph: true })
  g.setGraph({ rankdir: 'LR', nodesep: 24, ranksep: 70 })
  g.setDefaultEdgeLabel(() => ({}))
  for (const n of nodes) g.setNode(n.id, { width: NODE_WIDTH, height: NODE_HEIGHT })
  edges.forEach((e, i) => g.setEdge(e.source, e.target, { width: (e.label?.length ?? 0) * LABEL_CHAR_WIDTH, height: e.label ? 16 : 0 }, e.id ?? String(i)))
  dagre.layout(g)
  return {
    nodes: nodes.map((n) => {
      const p = g.node(n.id)
      return {
        id: n.id,
        type: 'entity',
        position: { x: p.x - NODE_WIDTH / 2, y: p.y - NODE_HEIGHT / 2 },
        data: { kind: n.kind, label: n.label, sublabel: n.sublabel ?? null, link: n.link, icon: n.icon ?? null },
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
