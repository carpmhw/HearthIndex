import dagre from '@dagrejs/dagre'
import type { DeviceIconKey } from './deviceIcons'

export type GraphNodeIn = { id: string; kind: string; label: string; sublabel?: string | null; link: string; icon?: DeviceIconKey | null }
// kind：flow 為依序經過的轉送；deployment 為 Tunnel 部署在哪台主機（Connector），畫成虛線、不算轉送
export type GraphEdgeIn = { source: string; target: string; label?: string | null; kind?: string }

export type LaidOutNode = {
  id: string
  type: 'entity'
  position: { x: number; y: number }
  data: { kind: string; label: string; sublabel: string | null; link: string; icon: DeviceIconKey | null }
}

export type LaidOutEdge = { id: string; source: string; target: string; label?: string; deployment: boolean }

export const NODE_WIDTH = 190
export const NODE_HEIGHT = 56

// 以 dagre 自動排版（由左到右的階層），轉成 Vue Flow 需要的節點與連線格式；節點保留詳細頁連結供點擊跳轉。
export function layoutGraph(nodes: GraphNodeIn[], edges: GraphEdgeIn[]): { nodes: LaidOutNode[]; edges: LaidOutEdge[] } {
  const g = new dagre.graphlib.Graph()
  g.setGraph({ rankdir: 'LR', nodesep: 24, ranksep: 70 })
  g.setDefaultEdgeLabel(() => ({}))
  for (const n of nodes) g.setNode(n.id, { width: NODE_WIDTH, height: NODE_HEIGHT })
  for (const e of edges) g.setEdge(e.source, e.target)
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
    edges: edges.map((e) => ({ id: `${e.source}->${e.target}`, source: e.source, target: e.target, label: e.label ?? undefined, deployment: e.kind === 'deployment' })),
  }
}
