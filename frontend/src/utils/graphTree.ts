import type { GraphEdgeIn, GraphNodeIn } from './graphLayout'

// 階層清單的一列：depth 為縮排層級；edgeLabel 是從上一層連到這一列的連線標籤；
// isRef 表示這個節點已在前面展開過，這裡只列出參照、不再展開下游。
export type TreeRow = { key: string; depth: number; node: GraphNodeIn; edgeLabel: string | null; isRef: boolean }

// 把關聯圖轉成可在手機閱讀的階層清單，資料與圖相同（同一份 nodes／edges）。
// 依有向邊由根往下展開，根為沒有上游的節點（依原節點順序）；每個節點只展開一次，
// 再次遇到（共用下游或環）時以參照列出，因此遍歷一定會結束。根展開完後，
// 仍未列出的節點（只存在於環上）依原順序補為根，確保每個節點都能到達。
export function flattenGraph(nodes: GraphNodeIn[], edges: GraphEdgeIn[]): TreeRow[] {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const children = new Map<string, GraphEdgeIn[]>()
  const hasParent = new Set<string>()
  for (const e of edges) {
    if (!byId.has(e.source) || !byId.has(e.target)) continue
    children.set(e.source, [...(children.get(e.source) ?? []), e])
    hasParent.add(e.target)
  }

  const rows: TreeRow[] = []
  const expanded = new Set<string>()
  // 以堆疊代替遞迴，深層資料不會撐爆呼叫堆疊；子節點反向推入以維持原連線順序
  const walk = (rootId: string) => {
    const stack: { id: string; depth: number; edgeLabel: string | null }[] = [{ id: rootId, depth: 0, edgeLabel: null }]
    while (stack.length) {
      const { id, depth, edgeLabel } = stack.pop()!
      const isRef = expanded.has(id)
      rows.push({ key: `${rows.length}:${id}`, depth, node: byId.get(id)!, edgeLabel, isRef })
      if (isRef) continue
      expanded.add(id)
      const next = children.get(id) ?? []
      for (let i = next.length - 1; i >= 0; i--) stack.push({ id: next[i].target, depth: depth + 1, edgeLabel: next[i].label ?? null })
    }
  }

  for (const n of nodes) if (!hasParent.has(n.id)) walk(n.id)
  for (const n of nodes) if (!expanded.has(n.id)) walk(n.id)
  return rows
}
