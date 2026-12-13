import { describe, expect, it } from 'vitest'
import { layoutGraph } from './graphLayout'

const nodes = [
  { id: 'device:1', kind: 'device', label: 'Proxmox-1', sublabel: 'Proxmox 主機', link: '/devices/1' },
  { id: 'device:2', kind: 'device', label: 'VM-1', sublabel: '虛擬機', link: '/devices/2' },
  { id: 'service:3', kind: 'service', label: 'Homepage', sublabel: null, link: '/services/3' },
]
const edges = [
  { source: 'device:1', target: 'device:2', label: '安裝於' },
  { source: 'device:2', target: 'service:3' },
]

describe('layoutGraph', () => {
  it('每個節點保留對應的詳細頁連結', () => {
    const result = layoutGraph(nodes, edges)
    expect(Object.fromEntries(result.nodes.map((n) => [n.id, n.data.link]))).toEqual({
      'device:1': '/devices/1',
      'device:2': '/devices/2',
      'service:3': '/services/3',
    })
  })

  it('由左到右依階層排列', () => {
    const x = Object.fromEntries(layoutGraph(nodes, edges).nodes.map((n) => [n.id, n.position.x]))
    expect(x['device:1']).toBeLessThan(x['device:2'])
    expect(x['device:2']).toBeLessThan(x['service:3'])
  })

  it('連線帶標籤並有唯一 id', () => {
    const result = layoutGraph(nodes, edges)
    expect(result.edges.map((e) => e.id)).toEqual(['device:1->device:2', 'device:2->service:3'])
    expect(result.edges[0].label).toBe('安裝於')
    expect(result.edges[1].label).toBeUndefined()
  })
})

describe('平行邊與連線語意', () => {
  const services = [
    { id: 'service:a', kind: 'service', label: 'A', link: '/services/a' },
    { id: 'service:b', kind: 'service', label: 'B', link: '/services/b' },
  ]

  it('同一對節點的多筆關聯各自保留 id、標籤與語意，並分開排線', () => {
    const result = layoutGraph(services, [
      { id: 'dep:1', source: 'service:a', target: 'service:b', label: 'API 呼叫', kind: 'dependency' },
      { id: 'dep:2', source: 'service:a', target: 'service:b', label: '快取', kind: 'dependency' },
      { id: 'dep:3', source: 'service:b', target: 'service:a', label: 'API 呼叫', kind: 'dependency' },
    ])
    expect(result.edges.map((e) => e.id)).toEqual(['dep:1', 'dep:2', 'dep:3'])
    expect(result.edges.map((e) => e.semantic)).toEqual(['dependency', 'dependency', 'dependency'])
    const [first, second, back] = result.edges
    expect(first.offset).not.toBe(second.offset)
    expect(Math.abs(first.offset - second.offset)).toBeGreaterThanOrEqual(20)
    // 反方向不是平行邊，不需要偏移
    expect(back.offset).toBe(0)
  })

  it('沒有 id 的舊資料仍以起訖組成 id，部署線保留虛線語意', () => {
    const [edge] = layoutGraph(services, [{ source: 'service:a', target: 'service:b', kind: 'deployment' }]).edges
    expect(edge.id).toBe('service:a->service:b')
    expect(edge.semantic).toBe('deployment')
    expect(edge.deployment).toBe(true)
    expect(edge.offset).toBe(0)
  })
})
