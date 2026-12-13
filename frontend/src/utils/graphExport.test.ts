import { describe, expect, it } from 'vitest'
import {
  ExportTooLargeError,
  exportFileName,
  maskGraph,
  maskText,
  pngSize,
  renderGraphSvg,
  renderZonesSvg,
  selectScope,
  selectZones,
  type SvgOptions,
  type ThemeColors,
} from './graphExport'
import { NODE_HEIGHT, NODE_WIDTH, layoutGraph } from './graphLayout'

const nodes = [
  { id: 'url:1', kind: 'url', label: 'https://git.example.com/', link: '/access/1' },
  { id: 'service:2', kind: 'service', label: 'Gitea', sublabel: 'Port 3000', link: '/services/2' },
  { id: 'device:3', kind: 'device', label: 'VM-1', sublabel: '192.168.50.21', link: '/devices/3', icon: 'server' as const },
  { id: 'device:4', kind: 'device', label: '孤立設備', link: '/devices/4' },
]
const edges = [
  { id: 'a', source: 'url:1', target: 'service:2', label: '外網', kind: 'flow' },
  { id: 'b', source: 'service:2', target: 'device:3', kind: 'flow' },
  { id: 'c', source: 'url:1', target: 'device:3', label: 'Connector', kind: 'deployment' },
]
const layout = layoutGraph(nodes, edges)
const pos = Object.fromEntries(layout.nodes.map((n) => [n.id, n.position]))

const colors: ThemeColors = {
  ink: '#111111',
  inkSoft: '#555555',
  paper: '#ffffff',
  panel: '#fafafa',
  line: '#dddddd',
  primary: '#2b5f9e',
  amber: '#b7791f',
  orange: '#e2832d',
  success: '#2e9e63',
  tapeEdge: '#e2c94a',
  tapeWash: '#fffbe6',
  track: '#e6eaf0',
}
const options = (extra: Partial<SvgOptions> = {}): SvgOptions => ({
  title: 'HearthIndex 存取路徑',
  date: '2026-12-13',
  legend: true,
  background: '#ffffff',
  colors,
  kindLabels: { url: '存取網址', service: '服務', device: '設備' },
  iconSvg: () => '<path d="M1 1h22"/>',
  mask: false,
  ...extra,
})

describe('匯出範圍', () => {
  it('完整範圍包含所有節點與連線標籤，四周留白', () => {
    const full = selectScope(layout, 'full', null, null)
    expect(full.nodes).toHaveLength(4)
    expect(full.edges).toHaveLength(3)
    for (const p of Object.values(pos)) {
      expect(p.x).toBeGreaterThanOrEqual(full.bounds.x)
      expect(p.y).toBeGreaterThanOrEqual(full.bounds.y)
      expect(p.x + NODE_WIDTH).toBeLessThanOrEqual(full.bounds.x + full.bounds.width)
      expect(p.y + NODE_HEIGHT).toBeLessThanOrEqual(full.bounds.y + full.bounds.height)
    }
  })

  it('目前視野以畫布逆轉換取可見範圍，只留相交節點與兩端都在的連線', () => {
    // 放大兩倍並平移到只看得到 Gitea 所在的位置
    const p = pos['service:2']
    const viewport = { x: -p.x * 2 + 10, y: -p.y * 2 + 10, zoom: 2, width: 300, height: 140 }
    const scoped = selectScope(layout, 'viewport', viewport, null)
    expect(scoped.bounds).toEqual({ x: p.x - 5, y: p.y - 5, width: 150, height: 70 })
    expect(scoped.nodes.map((n) => n.id)).toEqual(['service:2'])
    expect(scoped.edges).toEqual([])
  })

  it('聚焦取直接上下游與連到聚焦節點的連線', () => {
    const scoped = selectScope(layout, 'focus', null, 'service:2')
    expect(scoped.nodes.map((n) => n.id).sort()).toEqual(['device:3', 'service:2', 'url:1'])
    expect(scoped.edges.map((e) => e.id).sort()).toEqual(['a', 'b'])
  })

  it('已篩選的圖資料就是匯出範圍：被篩掉的節點不會出現', () => {
    const filtered = layoutGraph(
      nodes.filter((n) => n.id !== 'device:4'),
      edges,
    )
    expect(selectScope(filtered, 'full', null, null).nodes.map((n) => n.id)).not.toContain('device:4')
  })
})

describe('網段配置匯出資料', () => {
  const groups = [
    { network: '主網段', zones: [{ key: '1', label: 'IoT', used: 3, total: 10 }, { key: '2', label: '伺服器', used: 5, total: 20 }] },
    { network: '訪客', zones: [{ key: '3', label: '訪客', used: 0, total: 50 }] },
  ]

  it('完整配置保留全部分區與用量', () => {
    expect(selectZones(groups, null)).toEqual(groups)
  })

  it('可見區域只取可見分區，整組看不到的網段省略', () => {
    expect(selectZones(groups, new Set(['2']))).toEqual([{ network: '主網段', zones: [{ key: '2', label: '伺服器', used: 5, total: 20 }] }])
  })

  it('SVG 含分區名稱、用量文字與用量條，沒有節點聚焦', () => {
    const { svg } = renderZonesSvg(groups, options({ title: 'HearthIndex 網段配置' }))
    expect(svg).toContain('IoT')
    expect(svg).toContain('3 / 10')
    expect(svg).toContain('主網段')
    expect(svg).toContain('已配置')
  })
})

describe('遮蔽', () => {
  it.each([
    ['192.168.50.21', '192.168.50.xxx'],
    ['git.example.com', 'git.***.***'],
    ['AA:BB:CC:DD:EE:FF', 'AA:BB:CC:**:**:**'],
    ['aa-bb-cc-dd-ee-ff', 'aa-bb-cc-**-**-**'],
    ['https://git.example.com:8443/api/', 'https://git.***.***:8443/api/'],
    ['http://192.168.50.21:3000/', 'http://192.168.50.xxx:3000/'],
    ['fd00:1:2:3:4:5:6:7', 'fd00:1:2:3:****:****:****:****'],
    ['外網・Access', '外網・Access'],
    ['監控採集・metrics 8100→8080/TCP・/metrics', '監控採集・metrics 8100→8080/TCP・/metrics'],
  ])('%s → %s', (input, expected) => {
    expect(maskText(input)).toBe(expected)
  })

  it('遮蔽輸出副本，原始圖資料不變', () => {
    const scoped = selectScope(layout, 'full', null, null)
    const before = JSON.stringify(scoped)
    const masked = maskGraph(scoped)
    expect(JSON.stringify(scoped)).toBe(before)
    expect(masked.nodes.find((n) => n.id === 'url:1')!.data.label).toBe('https://git.***.***/')
    expect(masked.nodes.find((n) => n.id === 'device:3')!.data.sublabel).toBe('192.168.50.xxx')
  })
})

describe('SVG', () => {
  const full = selectScope(layout, 'full', null, null)

  it('獨立向量檔：繁中、圖示、箭頭、虛線、背景、標題、日期與圖例', () => {
    const { svg, width, height } = renderGraphSvg(full, options())
    expect(svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"')).toBe(true)
    expect(svg).toContain(`viewBox="0 0 ${width} ${height}"`)
    expect(svg).toContain('孤立設備')
    expect(svg).toContain('<path d="M1 1h22"/>')
    expect(svg).toContain('marker-end="url(#m0)"')
    expect(svg).toContain('stroke-dasharray="5 4"')
    expect(svg).toContain('<rect width="100%" height="100%" fill="#ffffff"/>')
    expect(svg).toContain('HearthIndex 存取路徑')
    expect(svg).toContain('匯出日期 2026-12-13')
    expect(svg).toContain('Connector 部署')
    // 不引用外部資源、不嵌點陣圖、不帶原始連結或節點 id
    expect(svg).not.toMatch(/href|<image|\/devices\/|device:3|url\(http/)
  })

  it('透明背景與關閉標題、日期、圖例', () => {
    const { svg } = renderGraphSvg(full, options({ background: null, title: null, date: null, legend: false }))
    expect(svg).not.toContain('height="100%"')
    expect(svg).not.toContain('匯出日期')
    expect(svg).not.toContain('Connector 部署')
  })

  it('啟用遮蔽時原始內容找不到完整位址', () => {
    const graph = layoutGraph(
      [
        { id: 'url:1', kind: 'url', label: 'https://git.example.com/', link: '/a' },
        { id: 'device:2', kind: 'device', label: 'NAS', sublabel: '192.168.50.21', link: '/b' },
        { id: 'device:3', kind: 'device', label: 'AP', sublabel: 'AA:BB:CC:DD:EE:FF', link: '/c' },
      ],
      [{ source: 'url:1', target: 'device:2', label: '經 git.example.com' }],
    )
    const { svg } = renderGraphSvg(selectScope(graph, 'full', null, null), options({ mask: true, title: 'HearthIndex git.example.com' }))
    for (const value of ['192.168.50.21', 'git.example.com', 'AA:BB:CC:DD:EE:FF', 'example']) expect(svg).not.toContain(value)
    expect(svg).toContain('192.168.50.xxx')
    expect(svg).toContain('git.***.***')
    expect(svg).toContain('AA:BB:CC:**:**:**')
    const { svg: plain } = renderGraphSvg(selectScope(graph, 'full', null, null), options())
    expect(plain).toContain('192.168.50.21')
  })
})

describe('PNG 尺寸與檔名', () => {
  it('倍率作用於整張圖', () => {
    expect([1, 2, 3].map((s) => pngSize(400, 300, s))).toEqual([
      { width: 400, height: 300 },
      { width: 800, height: 600 },
      { width: 1200, height: 900 },
    ])
  })

  it('超過畫布上限時拋出，讓介面提示改用 SVG', () => {
    expect(() => pngSize(6000, 100, 3)).toThrow(ExportTooLargeError)
    expect(() => pngSize(12000, 12000, 2)).toThrow(ExportTooLargeError)
  })

  it('檔名含 HearthIndex、圖名、日期與副檔名', () => {
    expect(exportFileName('存取路徑', '2026-12-13', 'svg')).toBe('HearthIndex-存取路徑-2026-12-13.svg')
  })
})
