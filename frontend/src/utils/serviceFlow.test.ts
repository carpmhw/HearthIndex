import { describe, expect, it } from 'vitest'
import { layoutGraph, type GraphEdgeIn } from './graphLayout'
import { flattenGraph } from './graphTree'
import { flowSentence, presentEdges } from './serviceFlow'

const service = (id: string) => ({ id, kind: 'service', label: id, link: `/services/${id}` })

// Alloy 採集 Exporter（反向）、寫入 Prometheus（正向）
const alloyNodes = [service('alloy'), service('exporter'), service('prom')]
const alloyEdges: GraphEdgeIn[] = [
  { id: 'dep:1', source: 'alloy', target: 'exporter', label: '監控採集・/metrics', kind: 'scrape', flow: 'reverse' },
  { id: 'dep:2', source: 'alloy', target: 'prom', label: '資料寫入', kind: 'dependency', flow: 'forward' },
]

const summary = (edges: GraphEdgeIn[]) => edges.map((e) => `${e.id}:${e.source}>${e.target}:${e.arrows}`)

describe('presentEdges', () => {
  it('依賴模式沿原方向畫終點箭頭', () => {
    expect(summary(presentEdges(alloyEdges, 'dependency'))).toEqual(['dep:1:alloy>exporter:end', 'dep:2:alloy>prom:end'])
  })

  it('資料流向模式只交換反向的起訖，保留 id、標籤與語意，原始資料不變', () => {
    const before = structuredClone(alloyEdges)
    const shown = presentEdges(alloyEdges, 'flow')
    expect(summary(shown)).toEqual(['dep:1:exporter>alloy:end', 'dep:2:alloy>prom:end'])
    expect(shown[0]).toMatchObject({ label: '監控採集・/metrics', kind: 'scrape', flow: 'reverse' })
    expect(alloyEdges).toEqual(before)
  })

  it('雙向畫兩端、無方向不畫，都維持原順序且不增加反向邊', () => {
    const edges: GraphEdgeIn[] = [
      { id: 'dep:3', source: 'a', target: 'b', flow: 'both' },
      { id: 'dep:4', source: 'a', target: 'b', flow: 'none' },
    ]
    expect(summary(presentEdges(edges, 'flow'))).toEqual(['dep:3:a>b:both', 'dep:4:a>b:none'])
  })

  it('沒有流向的連線（其他圖種）兩種模式都不變', () => {
    const edges: GraphEdgeIn[] = [{ source: 'x', target: 'y', label: '安裝於' }]
    expect(summary(presentEdges(edges, 'flow'))).toEqual(['undefined:x>y:end'])
  })
})

describe('資料流向排版', () => {
  it('Alloy 範例在資料流向模式排成 Exporter → Alloy → Prometheus，切回依賴模式由 Alloy 起頭', () => {
    const x = (mode: 'dependency' | 'flow') => Object.fromEntries(layoutGraph(alloyNodes, presentEdges(alloyEdges, mode)).nodes.map((n) => [n.id, n.position.x]))
    const flow = x('flow')
    expect(flow.exporter).toBeLessThan(flow.alloy)
    expect(flow.alloy).toBeLessThan(flow.prom)
    const dependency = x('dependency')
    expect(dependency.alloy).toBeLessThan(dependency.exporter)
    expect(dependency.alloy).toBeLessThan(dependency.prom)
  })

  it('排版結果帶出箭頭位置；部署線一律不畫箭頭', () => {
    const laid = layoutGraph(
      [service('a'), service('b')],
      [
        { id: 'p', source: 'a', target: 'b', arrows: 'both' },
        { id: 'q', source: 'a', target: 'b', arrows: 'none' },
        { id: 'r', source: 'b', target: 'a', kind: 'deployment' },
      ],
    )
    expect(laid.edges.map((e) => e.arrows)).toEqual(['both', 'none', 'none'])
  })

  it('反向交換後與既有連線同向時視為平行邊分開排線', () => {
    const edges: GraphEdgeIn[] = [
      { id: 'dep:1', source: 'a', target: 'b', flow: 'forward' },
      { id: 'dep:2', source: 'b', target: 'a', flow: 'reverse' },
    ]
    const [first, second] = layoutGraph([service('a'), service('b')], presentEdges(edges, 'flow')).edges
    expect(first.offset).not.toBe(second.offset)
    expect(layoutGraph([service('a'), service('b')], presentEdges(edges, 'dependency')).edges.map((e) => e.offset)).toEqual([0, 0])
  })
})

describe('資料流向階層清單', () => {
  const rows = (edges: GraphEdgeIn[], nodes = alloyNodes) =>
    flattenGraph(nodes, edges).map((r) => `${r.depth}:${r.node.id}${r.isRef ? '(參照)' : ''}${r.arrows ? `[${r.arrows}]` : ''}`)

  it('清單與圖使用同一份展示連線', () => {
    expect(rows(presentEdges(alloyEdges, 'flow'))).toEqual(['0:exporter', '1:alloy[end]', '2:prom[end]'])
    expect(rows(presentEdges(alloyEdges, 'dependency'))).toEqual(['0:alloy', '1:exporter[end]', '1:prom[end]'])
  })

  it('平行的雙向與無方向各自一列，循環有限展開', () => {
    const edges: GraphEdgeIn[] = [
      { id: 'dep:1', source: 'a', target: 'b', flow: 'both' },
      { id: 'dep:2', source: 'a', target: 'b', flow: 'none' },
      { id: 'dep:3', source: 'a', target: 'b', flow: 'reverse' },
    ]
    expect(rows(presentEdges(edges, 'flow'), [service('a'), service('b')])).toEqual(['0:a', '1:b[both]', '2:a(參照)[end]', '1:b(參照)[none]'])
  })
})

describe('flowSentence', () => {
  it('以原依賴的來源與目標描述四種流向', () => {
    expect(flowSentence('forward', 'Alloy', 'Prometheus')).toBe('Alloy → Prometheus')
    expect(flowSentence('reverse', 'Alloy', 'Exporter')).toBe('Exporter → Alloy')
    expect(flowSentence('both', 'A', 'B')).toBe('A ↔ B')
    expect(flowSentence('none', 'A', 'B')).toBe('A — B（無方向）')
  })
})
