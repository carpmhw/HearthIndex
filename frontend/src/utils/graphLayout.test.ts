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

describe('多行節點排版', () => {
  // 固定字寬：每字 7px，副標可用 165px，一行最多 23 字
  const measure = (text: string) => [...text].length * 7
  const FOUR = 'Port 8000→8000/TCP、8388→8388/TCP、8388→8388/UDP、9999→9999/TCP'
  const TWO = 'Port 8642→8642/TCP、9119→9119/TCP'
  const LONG = 'a'.repeat(50)
  const hostNodes = [
    { id: 'device:1', kind: 'device', label: '主機', link: '/devices/1' },
    { id: 'service:none', kind: 'service', label: '無副標', link: '/services/0' },
    { id: 'service:one', kind: 'service', label: 'Portainer', sublabel: 'Port 9000', link: '/services/1' },
    { id: 'service:two', kind: 'service', label: 'Hermes Agent', sublabel: TWO, link: '/services/2' },
    { id: 'service:four', kind: 'service', label: 'gluetun', sublabel: FOUR, link: '/services/4' },
    { id: 'service:long', kind: 'service', label: '超長單項', sublabel: LONG, link: '/services/5' },
    { id: 'service:four2', kind: 'service', label: 'metatube', sublabel: FOUR, link: '/services/6' },
  ]
  const hostEdges = hostNodes.slice(1).map((n) => ({ source: 'device:1', target: n.id }))
  const result = layoutGraph(hostNodes, hostEdges, measure)
  const byId = Object.fromEntries(result.nodes.map((n) => [n.id, n]))

  it('副標依「、」與字寬分行，串接後還原原文且每行不超過 165px', () => {
    expect(byId['service:four'].data.sublabelLines).toEqual(['Port 8000→8000/TCP、', '8388→8388/TCP、', '8388→8388/UDP、', '9999→9999/TCP'])
    expect(byId['service:long'].data.sublabelLines).toEqual(['a'.repeat(23), 'a'.repeat(23), 'a'.repeat(4)])
    for (const n of result.nodes) {
      const lines = n.data.sublabelLines
      expect(lines.join('')).toBe(n.data.sublabel ?? '')
      for (const line of lines) expect(measure(line)).toBeLessThanOrEqual(165)
    }
    expect(byId['service:none'].data.sublabelLines).toEqual([])
  })

  it('手動換行保留空行，每一段仍依可用寬度分行', () => {
    const sublabel = `甲\r\n\n${'a'.repeat(24)}\r乙\n`
    const [n] = layoutGraph([{ ...hostNodes[0], sublabel }], [], measure).nodes
    expect(n.data.sublabel).toBe(sublabel)
    expect(n.data.sublabelLines).toEqual(['甲', '', 'a'.repeat(23), 'a', '乙', ''])
    expect(n.data.height).toBe(143)
  })

  it('高度依行數計算，無副標至少 56px', () => {
    expect(byId['service:none'].data.height).toBeGreaterThanOrEqual(56)
    expect(byId['device:1'].data.height).toBeGreaterThanOrEqual(56)
    for (const n of result.nodes) expect(n.data.height).toBeGreaterThanOrEqual(14 + 16 + 17 + 16 * n.data.sublabelLines.length)
    expect(byId['service:four'].data.height).toBeGreaterThan(byId['service:one'].data.height)
  })

  it('同欄相鄰節點外框至少相隔 24px', () => {
    const columns = new Map<number, typeof result.nodes>()
    for (const n of result.nodes) columns.set(n.position.x, [...(columns.get(n.position.x) ?? []), n])
    const services = columns.get(byId['service:four'].position.x)!
    expect(services).toHaveLength(6)
    services.sort((a, b) => a.position.y - b.position.y)
    for (let i = 1; i < services.length; i++) {
      const prev = services[i - 1]
      expect(services[i].position.y - (prev.position.y + prev.data.height)).toBeGreaterThanOrEqual(24)
    }
  })

  it('未提供量寬函數時仍可排版（估計字寬）', () => {
    const [n] = layoutGraph([{ id: 'service:x', kind: 'service', label: 'x', sublabel: FOUR, link: '/' }], []).nodes
    expect(n.data.sublabelLines.join('')).toBe(FOUR)
    expect(n.data.sublabelLines.length).toBeGreaterThan(1)
  })
})
