import type { GraphEdgeIn } from './graphLayout'

// 服務關聯的資料流向（相對於依賴的來源→目標）：forward＝來源傳給目標、reverse＝目標傳給來源
export type Flow = 'forward' | 'reverse' | 'both' | 'none'
// 依賴圖的檢視模式：dependency＝依來源到目標（使用關係）；flow＝依有效資料流向
export type DependencyMode = 'dependency' | 'flow'
// 連線的箭頭位置：end＝終點、both＝兩端、none＝不畫
export type Arrows = 'end' | 'both' | 'none'

export const FLOW_LABELS: Record<Flow, string> = { forward: '正向', reverse: '反向', both: '雙向', none: '無方向' }
export const FLOW_OPTIONS = (Object.keys(FLOW_LABELS) as Flow[]).map((value) => ({ label: FLOW_LABELS[value], value }))

// 以兩端名稱描述流向，來源與目標固定採原依賴定義，從哪一端查看都不翻轉
export function flowSentence(flow: Flow, source: string, target: string): string {
  switch (flow) {
    case 'forward':
      return `${source} → ${target}`
    case 'reverse':
      return `${target} → ${source}`
    case 'both':
      return `${source} ↔ ${target}`
    case 'none':
      return `${source} — ${target}（無方向）`
  }
}

// 依檢視模式產生展示用連線，排版、畫面、清單、聚焦與匯出共用同一份，避免只翻箭頭而排版仍相反。
// 依賴模式與沒有流向的圖（其他圖種、Connector 部署）一律沿原方向畫終點箭頭（部署線由畫面自行略過）；
// 資料流向模式下反向只交換起訖（保留 id 與標籤），雙向與無方向維持原順序以穩定排版，不額外增加反向邊。
// 回傳新陣列與新物件，不修改原始連線。
export function presentEdges(edges: GraphEdgeIn[], mode: DependencyMode): GraphEdgeIn[] {
  return edges.map((e): GraphEdgeIn => {
    if (mode === 'dependency' || !e.flow) return { ...e, arrows: 'end' }
    if (e.flow === 'reverse') return { ...e, source: e.target, target: e.source, arrows: 'end' }
    return { ...e, arrows: e.flow === 'forward' ? 'end' : e.flow }
  })
}
