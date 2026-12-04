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
