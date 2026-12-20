import {
  KIND_LINE,
  LABEL_LINE,
  NODE_PADDING_X,
  NODE_STRIPE,
  NODE_WIDTH,
  SUB_LINE,
  SUB_WIDTH,
  estimateSublabel,
  textWidth,
  wrapSublabel,
  type LaidOutEdge,
  type LaidOutNode,
  type Measure,
} from './graphLayout'
import type { Arrows } from './serviceFlow'

// 關聯圖匯出：在本機把目前的圖資料（已套用篩選）轉成獨立 SVG，PNG 再由同一份 SVG 繪製，兩種格式內容一致。
// 這裡只做計算與字串生成，不碰 DOM；圖示 SVG、主題顏色與 PNG 轉換由呼叫端（瀏覽器）提供。

export type Rect = { x: number; y: number; width: number; height: number }
// Vue Flow 的視野：畫布座標 = (螢幕座標 - x) / zoom；width／height 為畫布可見範圍（px）
export type Viewport = { x: number; y: number; zoom: number; width: number; height: number }
export type ExportScope = 'full' | 'viewport' | 'focus'
export type ExportGraph = { nodes: LaidOutNode[]; edges: LaidOutEdge[]; bounds: Rect }

const PADDING = 24
const LABEL_FONT = 11

export { textWidth }

// 連線兩端與標籤位置，與畫面相同：來源右側中點到目標左側中點（各依自己的高度）；平行邊以垂直偏移的二次曲線分開
export function edgeGeometry(edge: LaidOutEdge, byId: Map<string, LaidOutNode>) {
  const source = byId.get(edge.source)!
  const target = byId.get(edge.target)!
  const sx = source.position.x + NODE_WIDTH
  const sy = source.position.y + source.data.height / 2
  const tx = target.position.x
  const ty = target.position.y + target.data.height / 2
  if (edge.offset) {
    const dx = tx - sx
    const dy = ty - sy
    const length = Math.hypot(dx, dy) || 1
    const cx = (sx + tx) / 2 - (dy / length) * edge.offset * 2
    const cy = (sy + ty) / 2 + (dx / length) * edge.offset * 2
    return { path: `M ${sx},${sy} Q ${cx},${cy} ${tx},${ty}`, labelX: (sx + 2 * cx + tx) / 4, labelY: (sy + 2 * cy + ty) / 4 }
  }
  const curve = Math.max(Math.abs(tx - sx) / 2, 25)
  return { path: `M ${sx},${sy} C ${sx + curve},${sy} ${tx - curve},${ty} ${tx},${ty}`, labelX: (sx + tx) / 2, labelY: (sy + ty) / 2 }
}

// 節點、連線與標籤的外框聯集，四周加留白；空圖回傳零尺寸
function boundsOf(nodes: LaidOutNode[], edges: LaidOutEdge[]): Rect {
  if (!nodes.length) return { x: 0, y: 0, width: 0, height: 0 }
  const byId = new Map(nodes.map((n) => [n.id, n]))
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  const add = (x: number, y: number, w: number, h: number) => {
    minX = Math.min(minX, x)
    minY = Math.min(minY, y)
    maxX = Math.max(maxX, x + w)
    maxY = Math.max(maxY, y + h)
  }
  for (const n of nodes) add(n.position.x, n.position.y, NODE_WIDTH, n.data.height)
  for (const e of edges) {
    const g = edgeGeometry(e, byId)
    const w = e.label ? textWidth(e.label, LABEL_FONT) + 8 : 0
    add(g.labelX - w / 2, g.labelY - 9 - Math.abs(e.offset), w, 18 + Math.abs(e.offset) * 2)
  }
  return { x: minX - PADDING, y: minY - PADDING, width: maxX - minX + PADDING * 2, height: maxY - minY + PADDING * 2 }
}

// 依範圍取出要輸出的節點與連線（只用已通過篩選的圖資料）：
// full＝全部；viewport＝把目前畫布逆算回圖座標後，取與可見範圍相交的節點與其間的連線，邊界就是可見範圍；
// focus＝聚焦節點與其直接上下游，以及連到聚焦節點的連線。
export function selectScope(layout: { nodes: LaidOutNode[]; edges: LaidOutEdge[] }, scope: ExportScope, viewport: Viewport | null, focus: string | null): ExportGraph {
  if (scope === 'viewport' && viewport) {
    const rect = { x: -viewport.x / viewport.zoom, y: -viewport.y / viewport.zoom, width: viewport.width / viewport.zoom, height: viewport.height / viewport.zoom }
    const nodes = layout.nodes.filter(
      (n) => n.position.x < rect.x + rect.width && n.position.x + NODE_WIDTH > rect.x && n.position.y < rect.y + rect.height && n.position.y + n.data.height > rect.y,
    )
    const ids = new Set(nodes.map((n) => n.id))
    return { nodes, edges: layout.edges.filter((e) => ids.has(e.source) && ids.has(e.target)), bounds: rect }
  }
  if (scope === 'focus' && focus) {
    const edges = layout.edges.filter((e) => e.source === focus || e.target === focus)
    const ids = new Set([focus, ...edges.flatMap((e) => [e.source, e.target])])
    const nodes = layout.nodes.filter((n) => ids.has(n.id))
    return { nodes, edges, bounds: boundsOf(nodes, edges) }
  }
  return { nodes: layout.nodes, edges: layout.edges, bounds: boundsOf(layout.nodes, layout.edges) }
}

// ── 網段配置 ──

export type ZoneBar = { key: string; label: string; used: number; total: number }
export type ZoneGroup = { network: string; zones: ZoneBar[] }

// 網段配置的輸出資料：完整配置，或只取畫面上可見的分區（visible 為可見分區的 key；整組不可見的網段不輸出）
export function selectZones(groups: ZoneGroup[], visible: Set<string> | null): ZoneGroup[] {
  if (!visible) return groups
  return groups.map((g) => ({ ...g, zones: g.zones.filter((z) => visible.has(z.key)) })).filter((g) => g.zones.length)
}

// ── 遮蔽 ──

const MAC = /\b([0-9A-Fa-f]{2})([:-])([0-9A-Fa-f]{2})\2([0-9A-Fa-f]{2})\2[0-9A-Fa-f]{2}\2[0-9A-Fa-f]{2}\2[0-9A-Fa-f]{2}\b/g
// IPv6：至少兩個冒號、由十六進位群組（可含 ::）組成；MAC 已先處理，不會被這裡吃掉
const IPV6 = /(?<![\w:])(?:[0-9A-Fa-f]{1,4}:){1,7}(?::|(?::[0-9A-Fa-f]{1,4}){1,7}|[0-9A-Fa-f]{1,4})(?![\w:])/g
// 網域：至少兩段、最後一段為 2 字以上的英文；IPv4 的最後一段是數字，不會被當成網域
const DOMAIN = /(?<![\w.-])([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)((?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,})(?![\w-])/g
const IPV4 = /\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b/g

// 遮蔽一段文字中的位址：MAC 保留前三組、IPv6 保留前半、網域保留第一段、IPv4 遮最後一段；網址中的位址一併處理。
// 順序固定（MAC → IPv6 → 網域 → IPv4），避免遮過的結果被下一條規則誤認。
export function maskText(text: string): string {
  return text
    .replace(MAC, (_m, a: string, sep: string, b: string, c: string) => [a, b, c, '**', '**', '**'].join(sep))
    .replace(IPV6, (m) => {
      if ((m.match(/:/g) ?? []).length < 2) return m
      const groups = m.split(':')
      const keep = Math.ceil(groups.length / 2)
      return [...groups.slice(0, keep), ...groups.slice(keep).map(() => '****')].join(':')
    })
    .replace(DOMAIN, (_m, first: string, rest: string) => first + rest.replace(/[^.]+/g, '***'))
    .replace(IPV4, (_m, a: string, b: string, c: string) => `${a}.${b}.${c}.xxx`)
}

// 遮蔽後的副標分行：先遮蔽完整原文再重新分行，不沿用原文的行（位址可能跨行，逐行遮蔽會漏掉）。
// 位置與高度不變，遮蔽文字變寬多出的行併入最後一行，繪製時再限制寬度
function maskLines(sublabel: string, maxLines: number, measure: Measure): string[] {
  const lines = wrapSublabel(maskText(sublabel), measure)
  return lines.length <= maxLines ? lines : [...lines.slice(0, maxLines - 1), lines.slice(maxLines - 1).join('')]
}

// 產生遮蔽後的輸出副本：節點與連線的文字都處理，原始圖資料不動；measure 須與排版相同
export function maskGraph(graph: ExportGraph, measure: Measure = estimateSublabel): ExportGraph {
  return {
    bounds: graph.bounds,
    nodes: graph.nodes.map((n) => {
      const sublabel = n.data.sublabel === null ? null : maskText(n.data.sublabel)
      const sublabelLines = n.data.sublabel === null ? [] : maskLines(n.data.sublabel, n.data.sublabelLines.length, measure)
      return { ...n, data: { ...n.data, label: maskText(n.data.label), sublabel, sublabelLines } }
    }),
    edges: graph.edges.map((e) => ({ ...e, label: e.label === undefined ? undefined : maskText(e.label) })),
  }
}

export function maskZones(groups: ZoneGroup[]): ZoneGroup[] {
  return groups.map((g) => ({ network: maskText(g.network), zones: g.zones.map((z) => ({ ...z, label: maskText(z.label) })) }))
}

// ── SVG ──

// 匯出所需的顏色，由呼叫端依所選主題自 style.css 的 token 解析
export type ThemeColors = Record<'ink' | 'inkSoft' | 'paper' | 'panel' | 'line' | 'primary' | 'amber' | 'orange' | 'success' | 'tapeEdge' | 'tapeWash' | 'track', string>

export type SvgOptions = {
  title: string | null
  date: string | null
  legend: boolean
  // null＝透明背景
  background: string | null
  colors: ThemeColors
  kindLabels: Record<string, string>
  // 設備圖示的 SVG 內容（不含外層 <svg>）；沒有時只畫文字
  iconSvg: (icon: string) => string | null
  mask: boolean
  // 服務依賴圖的箭頭圖例（說明目前模式下箭頭的意義）；其他圖不需要
  arrowLegend?: { arrows: Arrows; label: string }[]
  // 副標量寬函數，須與排版時相同；遮蔽後重新分行使用
  measure?: Measure
}

export const SEMANTIC_LABELS: Record<string, string> = {
  flow: '存取路徑',
  deployment: 'Connector 部署',
  proxy: '代理轉發',
  publish: '入站發布',
  scrape: '監控採集',
  dependency: '一般依賴',
  shared_network: '共用網路',
  gateway: '出站閘道',
}

const FONT = "'Noto Sans TC','PingFang TC','Microsoft JhengHei',system-ui,sans-serif"

function esc(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

// 超過寬度的文字截斷並加刪節號，避免溢出節點框
function fit(text: string, fontSize: number, width: number): string {
  if (textWidth(text, fontSize) <= width) return text
  let out = ''
  for (const ch of text) {
    if (textWidth(`${out}${ch}…`, fontSize) > width) break
    out += ch
  }
  return `${out}…`
}

function kindColor(kind: string, c: ThemeColors): string {
  return ({ device: c.primary, service: c.success, nginx_site: c.amber, location: c.amber, tunnel: c.orange, proxy: c.orange, hostname: c.tapeEdge, url: c.tapeEdge } as Record<string, string>)[kind] ?? c.inkSoft
}

// 連線語意的顏色、虛線與線寬，與 GraphView 的樣式相同
function edgeStyle(semantic: string, c: ThemeColors): { stroke: string; dash: string | null; width: number } {
  switch (semantic) {
    case 'deployment':
      return { stroke: c.inkSoft, dash: '5 4', width: 1 }
    case 'proxy':
      return { stroke: c.amber, dash: null, width: 2 }
    case 'publish':
      return { stroke: c.primary, dash: null, width: 2 }
    case 'scrape':
      return { stroke: c.success, dash: '6 4', width: 1 }
    case 'dependency':
      return { stroke: c.inkSoft, dash: '6 4', width: 1 }
    case 'shared_network':
      return { stroke: c.inkSoft, dash: '1 4', width: 2 }
    case 'gateway':
      return { stroke: c.orange, dash: '10 4 2 4', width: 1 }
    default:
      return { stroke: c.inkSoft, dash: null, width: 1 }
  }
}

type LegendItem = { swatch: string; label: string }

// 標題、日期與圖例的版面：上方標題列、下方圖例逐列換行；回傳各區高度與圖例項目位置
function frame(width: number, opts: SvgOptions, legend: LegendItem[]) {
  const header = opts.title || opts.date ? 52 : 0
  const rows: { x: number; y: number; item: LegendItem }[] = []
  let x = PADDING
  let y = 0
  for (const item of opts.legend ? legend : []) {
    const w = 36 + textWidth(item.label, 12) + 20
    if (x + w > width - PADDING && x > PADDING) {
      x = PADDING
      y += 22
    }
    rows.push({ x, y, item })
    x += w
  }
  const footer = rows.length ? y + 22 + PADDING : 0
  return { header, footer, rows }
}

function headerSvg(opts: SvgOptions, c: ThemeColors): string {
  let out = ''
  if (opts.title) out += `<text x="${PADDING}" y="30" font-size="18" font-weight="600" fill="${c.ink}">${esc(opts.title)}</text>`
  if (opts.date) out += `<text x="${PADDING}" y="${opts.title ? 46 : 30}" font-size="12" fill="${c.inkSoft}">匯出日期 ${esc(opts.date)}</text>`
  return out
}

function legendSvg(rows: { x: number; y: number; item: LegendItem }[], top: number): string {
  return rows.map((r) => `<g transform="translate(${r.x},${top + r.y})">${r.item.swatch}<text x="36" y="13" font-size="12">${esc(r.item.label)}</text></g>`).join('')
}

function wrap(width: number, height: number, opts: SvgOptions, body: string): string {
  const c = opts.colors
  const bg = opts.background ? `<rect width="100%" height="100%" fill="${opts.background}"/>` : ''
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${esc(FONT)}" fill="${c.ink}">` +
    (opts.title ? `<title>${esc(opts.title)}</title>` : '') +
    bg +
    body +
    '</svg>'
  )
}

// 節點圖轉成獨立 SVG：節點、圖示、文字、連線、箭頭與標籤都是向量圖元，不引用外部資源或點陣截圖；
// 識別碼重新編號（不沿用節點 id），也不輸出連結。遮蔽在量測與繪製前套用到輸出副本。
export function renderGraphSvg(source: ExportGraph, opts: SvgOptions): { svg: string; width: number; height: number } {
  const measure = opts.measure ?? estimateSublabel
  const graph = opts.mask ? maskGraph(source, measure) : source
  const c = opts.colors
  const title = opts.title && opts.mask ? maskText(opts.title) : opts.title
  const o = { ...opts, title }
  const kinds = [...new Set(graph.nodes.map((n) => n.data.kind))]
  const semantics = [...new Set(graph.edges.map((e) => e.semantic))]
  const legend: LegendItem[] = [
    ...kinds.map((k) => ({ swatch: `<rect x="0" y="3" width="28" height="12" rx="2" fill="${kindColor(k, c)}"/>`, label: opts.kindLabels[k] ?? k })),
    ...semantics.map((s) => {
      const st = edgeStyle(s, c)
      return { swatch: `<line x1="0" y1="9" x2="28" y2="9" stroke="${st.stroke}" stroke-width="2"${st.dash ? ` stroke-dasharray="${st.dash}"` : ''}/>`, label: SEMANTIC_LABELS[s] ?? s }
    }),
    // 箭頭示意直接畫三角形，不引用 marker，圖例與連線的箭頭定義互不影響
    ...(opts.arrowLegend ?? []).map((a) => ({
      swatch:
        `<line x1="${a.arrows === 'both' ? 6 : 0}" y1="9" x2="${a.arrows === 'none' ? 28 : 22}" y2="9" stroke="${c.inkSoft}" stroke-width="2"/>` +
        (a.arrows === 'none' ? '' : `<path d="M22,5 L28,9 L22,13 z" fill="${c.inkSoft}"/>`) +
        (a.arrows === 'both' ? `<path d="M6,5 L0,9 L6,13 z" fill="${c.inkSoft}"/>` : ''),
      label: a.label,
    })),
  ]
  const contentWidth = Math.max(graph.bounds.width, 320)
  const { header, footer, rows } = frame(contentWidth, o, legend)
  const width = Math.ceil(contentWidth)
  const height = Math.ceil(header + graph.bounds.height + footer)
  const byId = new Map(graph.nodes.map((n) => [n.id, n]))
  const markers = new Map<string, string>()
  const edgesSvg = graph.edges
    .filter((e) => byId.has(e.source) && byId.has(e.target))
    .map((e) => {
      const st = edgeStyle(e.semantic, c)
      const g = edgeGeometry(e, byId)
      // 箭頭與畫面相同：終點、兩端或不畫（部署線在排版時已設為不畫）；marker 以 auto-start-reverse 讓起點箭頭朝外
      let marker = ''
      if (e.arrows !== 'none') {
        if (!markers.has(st.stroke)) markers.set(st.stroke, `m${markers.size}`)
        const ref = `url(#${markers.get(st.stroke)})`
        marker = `${e.arrows === 'both' ? ` marker-start="${ref}"` : ''} marker-end="${ref}"`
      }
      let out = `<path d="${g.path}" fill="none" stroke="${st.stroke}" stroke-width="${st.width}"${st.dash ? ` stroke-dasharray="${st.dash}"` : ''}${st.dash === '1 4' ? ' stroke-linecap="round"' : ''}${marker}/>`
      if (e.label) {
        const w = textWidth(e.label, LABEL_FONT) + 8
        out += `<rect x="${g.labelX - w / 2}" y="${g.labelY - 8}" width="${w}" height="16" rx="3" fill="${c.panel}"/><text x="${g.labelX}" y="${g.labelY + 4}" font-size="${LABEL_FONT}" text-anchor="middle" fill="${c.ink}">${esc(e.label)}</text>`
      }
      return out
    })
    .join('')
  // 文字位置與畫面相同：內容區（種類、名稱、各行副標）在外框內垂直置中，每列以行高中線對齊文字中線
  const nodesSvg = graph.nodes
    .map((n) => {
      const { x, y } = n.position
      const d = n.data
      const h = d.height
      const urlKind = d.kind === 'url' || d.kind === 'hostname'
      const icon = d.icon ? opts.iconSvg(d.icon) : null
      const left = x + NODE_STRIPE + NODE_PADDING_X
      const kindX = icon ? left + 18 : left
      const top = y + (h - (KIND_LINE + LABEL_LINE + SUB_LINE * d.sublabelLines.length)) / 2
      const subs = d.sublabelLines
        .map((line, i) => {
          // 遮蔽或字型差異讓單行超過可用寬度時壓縮字距，維持原外框與行數
          const squeeze = measure(line) > SUB_WIDTH ? ` textLength="${SUB_WIDTH}" lengthAdjust="spacingAndGlyphs"` : ''
          return `<text x="${left}" y="${top + KIND_LINE + LABEL_LINE + SUB_LINE * i + SUB_LINE / 2}" dominant-baseline="central" font-size="12" fill="${c.inkSoft}" xml:space="preserve"${squeeze}>${esc(line)}</text>`
        })
        .join('')
      // 每個節點一個群組，外框、色條與文字一起，方便檢視與後製
      return (
        `<g><rect x="${x}" y="${y}" width="${NODE_WIDTH}" height="${h}" rx="6" fill="${urlKind ? c.tapeWash : c.panel}" stroke="${c.line}"/>` +
        `<rect x="${x}" y="${y}" width="${NODE_STRIPE}" height="${h}" rx="2" fill="${kindColor(d.kind, c)}"/>` +
        (icon ? `<svg x="${left}" y="${top + KIND_LINE / 2 - 7}" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="${c.inkSoft}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${icon}</svg>` : '') +
        `<text x="${kindX}" y="${top + KIND_LINE / 2}" dominant-baseline="central" font-size="12" fill="${c.inkSoft}">${esc(opts.kindLabels[d.kind] ?? d.kind)}</text>` +
        `<text x="${left}" y="${top + KIND_LINE + LABEL_LINE / 2}" dominant-baseline="central" font-size="13" font-weight="600" fill="${c.ink}">${esc(fit(d.label, 13, SUB_WIDTH))}</text>` +
        subs +
        '</g>'
      )
    })
    .join('')
  const defs =
    `<defs><clipPath id="area"><rect x="${graph.bounds.x}" y="${graph.bounds.y}" width="${graph.bounds.width}" height="${graph.bounds.height}"/></clipPath>` +
    [...markers].map(([color, id]) => `<marker id="${id}" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="${color}"/></marker>`).join('') +
    '</defs>'
  const body =
    defs +
    headerSvg(o, c) +
    `<g transform="translate(${-graph.bounds.x + (contentWidth - graph.bounds.width) / 2},${header - graph.bounds.y})"><g clip-path="url(#area)">${edgesSvg}${nodesSvg}</g></g>` +
    legendSvg(rows, header + graph.bounds.height)
  return { svg: wrap(width, height, o, body), width, height }
}

// 網段配置轉成分區文字與用量條；沒有節點與連線，也沒有聚焦
export function renderZonesSvg(source: ZoneGroup[], opts: SvgOptions): { svg: string; width: number; height: number } {
  const groups = opts.mask ? maskZones(source) : source
  const c = opts.colors
  const title = opts.title && opts.mask ? maskText(opts.title) : opts.title
  const o = { ...opts, title }
  const width = 640
  const legend: LegendItem[] = [
    { swatch: `<rect x="0" y="3" width="28" height="12" rx="2" fill="${c.primary}"/>`, label: '已配置' },
    { swatch: `<rect x="0" y="3" width="28" height="12" rx="2" fill="${c.track}"/>`, label: '可用' },
  ]
  const { header, footer, rows } = frame(width, o, legend)
  let y = header + 8
  let body = ''
  for (const group of groups) {
    body += `<text x="${PADDING}" y="${y + 18}" font-size="15" font-weight="600" fill="${c.ink}">${esc(group.network)}</text>`
    y += 30
    for (const z of group.zones) {
      const barX = PADDING + 190
      const barW = width - barX - 100
      const ratio = z.total ? Math.min(z.used / z.total, 1) : 0
      body +=
        `<text x="${PADDING}" y="${y + 14}" font-size="13" fill="${c.ink}">${esc(fit(z.label, 13, 180))}</text>` +
        `<rect x="${barX}" y="${y + 4}" width="${barW}" height="10" rx="5" fill="${c.track}"/>` +
        `<rect x="${barX}" y="${y + 4}" width="${barW * ratio}" height="10" rx="5" fill="${c.primary}"/>` +
        `<text x="${width - PADDING}" y="${y + 14}" font-size="12" text-anchor="end" fill="${c.inkSoft}">${z.used} / ${z.total}</text>`
      y += 26
    }
    y += 10
  }
  const height = Math.ceil(y + footer)
  return { svg: wrap(width, height, o, headerSvg(o, c) + body + legendSvg(rows, y)), width, height }
}

// 檔名：HearthIndex-圖名-日期.副檔名
export function exportFileName(graphName: string, date: string, ext: 'png' | 'svg'): string {
  return `HearthIndex-${graphName}-${date}.${ext}`
}

// 瀏覽器可處理的畫布上限（各瀏覽器最嚴格者）：單邊 16384px、總面積約 2.68 億像素
export const MAX_CANVAS_SIDE = 16384
export const MAX_CANVAS_AREA = 268_435_456

export class ExportTooLargeError extends Error {}

// PNG 的像素尺寸；超出畫布上限時拋出 ExportTooLargeError，讓介面提示降倍率或改用 SVG，而不是輸出空白或截斷的圖
export function pngSize(width: number, height: number, scale: number): { width: number; height: number } {
  const w = Math.ceil(width * scale)
  const h = Math.ceil(height * scale)
  if (w > MAX_CANVAS_SIDE || h > MAX_CANVAS_SIDE || w * h > MAX_CANVAS_AREA) throw new ExportTooLargeError('圖片太大')
  return { width: w, height: h }
}
