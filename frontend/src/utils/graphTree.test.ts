import { describe, expect, it } from 'vitest'
import { flattenGraph } from './graphTree'
import type { GraphEdgeIn, GraphNodeIn } from './graphLayout'

const node = (id: string, label = id, sublabel: string | null = null): GraphNodeIn => ({ id, kind: 'device', label, sublabel, link: `/x/${id}` })

// 列出每一列的「縮排、節點、是否為參照、連線標籤」以便比對
const rows = (nodes: GraphNodeIn[], edges: GraphEdgeIn[]) => flattenGraph(nodes, edges).map((r) => `${r.depth}:${r.node.id}${r.isRef ? '(參照)' : ''}${r.edgeLabel ? `[${r.edgeLabel}]` : ''}`)

describe('flattenGraph', () => {
  it('依連線方向展開，保留標籤、連結與次要文字', () => {
    const nodes = [node('host', 'Proxmox-1'), node('vm', 'VM-1'), node('svc', 'Homepage', 'Access 保護')]
    const edges = [
      { source: 'host', target: 'vm', label: '安裝於' },
      { source: 'vm', target: 'svc' },
    ]
    expect(rows(nodes, edges)).toEqual(['0:host', '1:vm[安裝於]', '2:svc'])
    const svc = flattenGraph(nodes, edges)[2]
    expect(svc.node.link).toBe('/x/svc')
    expect(svc.node.sublabel).toBe('Access 保護')
  })

  it('多個來源指向同一目標時，第一次展開、之後以參照列出且不重複展開', () => {
    const nodes = [node('a'), node('b'), node('tunnel'), node('nginx')]
    const edges = [
      { source: 'a', target: 'tunnel' },
      { source: 'b', target: 'tunnel' },
      { source: 'tunnel', target: 'nginx' },
    ]
    expect(rows(nodes, edges)).toEqual(['0:a', '1:tunnel', '2:nginx', '0:b', '1:tunnel(參照)'])
  })

  it('有環時遍歷會結束，環上沒有根的節點也會列出', () => {
    const nodes = [node('x'), node('y'), node('z')]
    const edges = [
      { source: 'x', target: 'y' },
      { source: 'y', target: 'z' },
      { source: 'z', target: 'x' },
    ]
    const result = rows(nodes, edges)
    expect(result).toEqual(['0:x', '1:y', '2:z', '3:x(參照)'])
  })

  it('孤立節點各自成為一列根節點', () => {
    expect(rows([node('solo'), node('a'), node('b')], [{ source: 'a', target: 'b' }])).toEqual(['0:solo', '0:a', '1:b'])
  })

  it('空圖回傳空清單', () => {
    expect(flattenGraph([], [])).toEqual([])
  })
})

describe('flattenGraph 服務依賴', () => {
  it('平行邊各自一列並保留標籤，第二次只列參照', () => {
    const nodes = [node('a'), node('b')]
    const edges = [
      { id: 'dep:1', source: 'a', target: 'b', label: 'API 呼叫' },
      { id: 'dep:2', source: 'a', target: 'b', label: '快取' },
      { id: 'dep:3', source: 'b', target: 'a', label: 'API 呼叫' },
    ]
    expect(rows(nodes, edges)).toEqual(['0:a', '1:b[API 呼叫]', '2:a(參照)[API 呼叫]', '1:b(參照)[快取]'])
  })

  it('沒有根的環以第一個節點為穩定起點', () => {
    const nodes = [node('p'), node('q')]
    const edges = [
      { source: 'q', target: 'p', label: '採集' },
      { source: 'p', target: 'q', label: '查詢' },
    ]
    expect(rows(nodes, edges)).toEqual(['0:p', '1:q[查詢]', '2:p(參照)[採集]'])
  })

  it('兩個來源共用同一目標、孤立服務各自為根', () => {
    const nodes = [node('grafana'), node('prom'), node('cad1'), node('cad2'), node('lonely')]
    const edges = [
      { source: 'grafana', target: 'prom', label: '資料查詢' },
      { source: 'prom', target: 'cad1', label: '監控採集' },
      { source: 'prom', target: 'cad2', label: '監控採集' },
      { source: 'lonely', target: 'cad1', label: '其他' },
    ]
    expect(rows(nodes, edges)).toEqual([
      '0:grafana',
      '1:prom[資料查詢]',
      '2:cad1[監控採集]',
      '2:cad2[監控採集]',
      '0:lonely',
      '1:cad1(參照)[其他]',
    ])
    expect(rows([node('solo')], [])).toEqual(['0:solo'])
  })
})
