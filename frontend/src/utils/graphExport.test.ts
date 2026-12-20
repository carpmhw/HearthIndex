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
  edgeGeometry,
  type SvgOptions,
  type ThemeColors,
} from './graphExport'
import { NODE_HEIGHT, NODE_WIDTH, layoutGraph, type GraphEdgeIn } from './graphLayout'
import { presentEdges } from './serviceFlow'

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
    for (const { position: p, data } of layout.nodes) {
      expect(p.x).toBeGreaterThanOrEqual(full.bounds.x)
      expect(p.y).toBeGreaterThanOrEqual(full.bounds.y)
      expect(p.x + NODE_WIDTH).toBeLessThanOrEqual(full.bounds.x + full.bounds.width)
      expect(p.y + data.height).toBeLessThanOrEqual(full.bounds.y + full.bounds.height)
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

describe('服務依賴圖的資料流向匯出', () => {
  const service = (id: string) => ({ id, kind: 'service', label: id, link: `/services/${id}` })
  const flowNodes = [service('Alloy'), service('Exporter'), service('Prometheus'), service('A'), service('B')]
  const flowEdges: GraphEdgeIn[] = [
    { id: 'dep:1', source: 'Alloy', target: 'Exporter', label: '監控採集', kind: 'scrape', flow: 'reverse' },
    { id: 'dep:2', source: 'Alloy', target: 'Prometheus', label: '資料寫入', kind: 'dependency', flow: 'forward' },
    { id: 'dep:3', source: 'A', target: 'B', label: 'API 呼叫', kind: 'dependency', flow: 'both' },
    { id: 'dep:4', source: 'A', target: 'B', label: '其他', kind: 'dependency', flow: 'none' },
  ]

  // 依連線 id 找出匯出的 <path> 元素（以畫面相同的幾何計算路徑字串比對）
  function pathOf(svg: string, laid: ReturnType<typeof layoutGraph>, id: string) {
    const byId = new Map(laid.nodes.map((n) => [n.id, n]))
    const edge = laid.edges.find((e) => e.id === id)!
    const d = edgeGeometry(edge, byId).path
    const match = svg.match(new RegExp(`<path d="${d.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"[^>]*/>`))
    expect(match, id).not.toBeNull()
    return { tag: match![0], edge, byId }
  }

  it('資料流向模式：反向箭頭從 Exporter 指向 Alloy，雙向畫兩端、無方向不畫', () => {
    const laid = layoutGraph(flowNodes, presentEdges(flowEdges, 'flow'))
    const { svg } = renderGraphSvg(selectScope(laid, 'full', null, null), options())
    const scrape = pathOf(svg, laid, 'dep:1')
    // 路徑起點在 Exporter 右側、終點在 Alloy 左側，終點有箭頭
    const exporter = scrape.byId.get('Exporter')!.position
    const alloy = scrape.byId.get('Alloy')!.position
    expect(scrape.tag.startsWith(`<path d="M ${exporter.x + NODE_WIDTH},${exporter.y + NODE_HEIGHT / 2}`)).toBe(true)
    expect(scrape.tag).toContain(` ${alloy.x},${alloy.y + NODE_HEIGHT / 2}"`)
    expect(scrape.tag).toContain('marker-end=')
    expect(scrape.tag).not.toContain('marker-start=')
    const both = pathOf(svg, laid, 'dep:3').tag
    expect(both).toContain('marker-start=')
    expect(both).toContain('marker-end=')
    const none = pathOf(svg, laid, 'dep:4').tag
    expect(none).not.toContain('marker-')
  })

  it('依賴模式：兩條都由 Alloy 指出，只有終點箭頭', () => {
    const laid = layoutGraph(flowNodes, presentEdges(flowEdges, 'dependency'))
    const { svg } = renderGraphSvg(selectScope(laid, 'full', null, null), options())
    for (const id of ['dep:1', 'dep:2']) {
      const { tag, byId } = pathOf(svg, laid, id)
      const alloy = byId.get('Alloy')!.position
      expect(tag.startsWith(`<path d="M ${alloy.x + NODE_WIDTH},${alloy.y + NODE_HEIGHT / 2}`)).toBe(true)
      expect(tag).toContain('marker-end=')
      expect(tag).not.toContain('marker-start=')
    }
  })

  it('圖例列出目前模式的箭頭意義，關閉圖例時不輸出', () => {
    const laid = layoutGraph(flowNodes, presentEdges(flowEdges, 'flow'))
    const arrowLegend = [
      { arrows: 'end' as const, label: '資料流向' },
      { arrows: 'both' as const, label: '雙向' },
      { arrows: 'none' as const, label: '無方向' },
    ]
    const { svg } = renderGraphSvg(selectScope(laid, 'full', null, null), options({ arrowLegend }))
    for (const label of ['資料流向', '雙向', '無方向']) expect(svg).toContain(`>${label}</text>`)
    const { svg: hidden } = renderGraphSvg(selectScope(laid, 'full', null, null), options({ arrowLegend, legend: false }))
    expect(hidden).not.toContain('>無方向</text>')
  })

  it('聚焦匯出保留雙向與無方向，遮蔽不外洩', () => {
    const nodes = [service('A'), { id: 'B', kind: 'service', label: 'B', sublabel: '192.168.50.21', link: '/b' }]
    const laid = layoutGraph(nodes, presentEdges(flowEdges.slice(2), 'flow'))
    const { svg } = renderGraphSvg(selectScope(laid, 'focus', null, 'A'), options({ mask: true }))
    expect(svg).not.toContain('192.168.50.21')
    expect(pathOf(svg, laid, 'dep:3').tag).toContain('marker-start=')
    expect(pathOf(svg, laid, 'dep:4').tag).not.toContain('marker-')
  })
})

describe('多行節點匯出', () => {
  it('手動換行與空行在原文及遮蔽圖中都保留垂直間距', () => {
    const graph = layoutGraph([{ id: 'a', label: '主機', kind: 'device', link: '/', sublabel: '甲\r\n\n乙' }], [])
    for (const mask of [false, true]) {
      const { svg } = renderGraphSvg(selectScope(graph, 'full', null, null), options({ mask }))
      const rows = [...svg.matchAll(/<text [^>]*y="([^"]+)"[^>]*xml:space="preserve"[^>]*>(.*?)<\/text>/g)]
      expect(rows.map((m) => m[2])).toEqual(['甲', '', '乙'])
      expect(Number(rows[2][1]) - Number(rows[0][1])).toBe(32)
    }
  })

  // 固定字寬：每字 7px，副標一行最多 23 字
  const measure = (text: string) => [...text].length * 7
  const FOUR = 'Port 8000→8000/TCP、8388→8388/TCP、8388→8388/UDP、9999→9999/TCP'
  const CROSS = 'proxy http://192.168.50.210:3000/'
  const multi = layoutGraph(
    [
      { id: 'url:1', kind: 'url', label: '入口', link: '/a' },
      { id: 'service:2', kind: 'service', label: 'gluetun', sublabel: FOUR, link: '/b' },
      { id: 'service:3', kind: 'service', label: 'metatube', sublabel: CROSS, link: '/c' },
      { id: 'device:4', kind: 'device', label: '主機', sublabel: '虛擬機', link: '/d' },
    ],
    [
      { id: 'a', source: 'url:1', target: 'service:2' },
      { id: 'b', source: 'service:2', target: 'device:4' },
      { id: 'c', source: 'service:3', target: 'device:4' },
    ],
    measure,
  )
  const byId = new Map(multi.nodes.map((n) => [n.id, n]))
  const gluetun = byId.get('service:2')!
  const opts = (extra: Partial<SvgOptions> = {}) => options({ measure, ...extra })
  const inside = (bounds: { y: number; height: number }, id: string) => {
    const n = byId.get(id)!
    expect(n.position.y).toBeGreaterThanOrEqual(bounds.y)
    expect(n.position.y + n.data.height).toBeLessThanOrEqual(bounds.y + bounds.height)
  }

  it('完整圖：範圍容納各節點高度，四筆映射逐行輸出，外框與色條同高', () => {
    const full = selectScope(multi, 'full', null, null)
    for (const id of byId.keys()) inside(full.bounds, id)
    const { svg } = renderGraphSvg(full, opts())
    for (const line of gluetun.data.sublabelLines) expect(svg).toContain(`>${line}</text>`)
    expect(gluetun.data.sublabelLines).toHaveLength(4)
    const { x, y } = gluetun.position
    expect(svg).toContain(`<rect x="${x}" y="${y}" width="${NODE_WIDTH}" height="${gluetun.data.height}"`)
    expect(svg).toContain(`<rect x="${x}" y="${y}" width="4" height="${gluetun.data.height}"`)
  })

  it('連線兩端各自接在節點側邊的垂直中心', () => {
    const url = byId.get('url:1')!
    const host = byId.get('device:4')!
    const into = edgeGeometry(multi.edges.find((e) => e.id === 'a')!, byId).path
    expect(into.startsWith(`M ${url.position.x + NODE_WIDTH},${url.position.y + url.data.height / 2}`)).toBe(true)
    expect(into.endsWith(` ${gluetun.position.x},${gluetun.position.y + gluetun.data.height / 2}`)).toBe(true)
    const out = edgeGeometry(multi.edges.find((e) => e.id === 'b')!, byId).path
    expect(out.startsWith(`M ${gluetun.position.x + NODE_WIDTH},${gluetun.position.y + gluetun.data.height / 2}`)).toBe(true)
    expect(out.endsWith(` ${host.position.x},${host.position.y + host.data.height / 2}`)).toBe(true)
  })

  it('聚焦範圍容納多行節點的最後一行', () => {
    const focused = selectScope(multi, 'focus', null, 'service:2')
    expect(focused.nodes.map((n) => n.id).sort()).toEqual(['device:4', 'service:2', 'url:1'])
    for (const id of ['url:1', 'service:2', 'device:4']) inside(focused.bounds, id)
  })

  it('目前視野只與多行節點下半部相交時仍包含該節點，邊界維持可見範圍', () => {
    const { x, y } = gluetun.position
    // 視野上緣在節點頂端下方 70px（超過最小高度 56），只看得到後幾行
    const viewport = { x: -(x - 10), y: -(y + 70), zoom: 1, width: 300, height: 60 }
    const scoped = selectScope(multi, 'viewport', viewport, null)
    expect(scoped.nodes.map((n) => n.id)).toContain('service:2')
    expect(scoped.bounds).toEqual({ x: x - 10, y: y + 70, width: 300, height: 60 })
  })

  it('遮蔽在分行前套用：跨行位址不外洩，行數與高度不變，來源不動', () => {
    const full = selectScope(multi, 'full', null, null)
    const metatube = byId.get('service:3')!
    // 原文分行時位址被拆在兩行
    expect(metatube.data.sublabelLines.length).toBeGreaterThan(1)
    expect(metatube.data.sublabelLines.some((l) => l.includes('192.168.50.210'))).toBe(false)
    const before = JSON.stringify(full)
    const masked = maskGraph(full, measure).nodes.find((n) => n.id === 'service:3')!
    expect(JSON.stringify(full)).toBe(before)
    expect(masked.data.sublabelLines.join('')).toBe(maskText(CROSS))
    expect(masked.data.sublabelLines.length).toBeLessThanOrEqual(metatube.data.sublabelLines.length)
    expect(masked.data.height).toBe(metatube.data.height)
    expect(masked.position).toEqual(metatube.position)
    const { svg } = renderGraphSvg(full, opts({ mask: true }))
    for (const value of ['192.168.50.210', '.210:3000']) expect(svg).not.toContain(value)
    for (const line of masked.data.sublabelLines) expect(svg).toContain(`${line}</text>`)
  })
})
