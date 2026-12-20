<script setup lang="ts">
import { NButton, NForm, NFormItem, NModal, NRadioButton, NRadioGroup, NSwitch } from 'naive-ui'
import { computed, createApp, h, ref, watch } from 'vue'
import { api, unwrap } from '../api/client'
import { DEVICE_ICONS, type DeviceIconKey } from '../utils/deviceIcons'
import {
  ExportTooLargeError,
  exportFileName,
  pngSize,
  renderGraphSvg,
  renderZonesSvg,
  selectScope,
  selectZones,
  type ThemeColors,
  type Viewport,
  type ZoneGroup,
} from '../utils/graphExport'
import { canvasMeasure, layoutGraph, type GraphEdgeIn, type GraphNodeIn } from '../utils/graphLayout'
import type { Arrows } from '../utils/serviceFlow'

// 匯出圖片：在本機把目前的圖（已套用篩選）產生為 PNG 或獨立 SVG 並下載，不上傳資料、不改變目前檢視。
// 節點圖傳 nodes／edges；網段配置傳 zones。viewport 為 null 表示沒有畫布（手機清單），停用視野與聚焦。
const props = defineProps<{
  graphName: string
  nodes?: GraphNodeIn[]
  edges?: GraphEdgeIn[]
  zones?: ZoneGroup[]
  // 網段配置「可見區域」的分區 key；節點圖用 viewport
  visibleZones?: () => Set<string>
  viewport: () => Viewport | null
  focus: string | null
  kindLabels: Record<string, string>
  // 服務依賴圖目前模式的箭頭圖例；edges 已是該模式的展示用連線
  arrowLegend?: { arrows: Arrows; label: string }[]
}>()
const show = defineModel<boolean>('show', { required: true })
// 與 GraphView 相同的副標量測，手機清單沒有畫布時排版結果也與畫面版本一致
const measure = canvasMeasure()

const state = ref({
  format: 'png' as 'png' | 'svg',
  scope: 'full' as 'full' | 'viewport' | 'focus',
  scale: 2,
  background: 'theme' as 'theme' | 'light' | 'dark' | 'transparent',
  title: true,
  date: true,
  legend: true,
  mask: false,
  error: null as string | null,
  busy: false,
})

const isZones = computed(() => !!props.zones)
// 沒有畫布（手機清單）時不能取目前視野；網段配置用可見區域，不需要畫布
const canViewport = computed(() => isZones.value || props.viewport() !== null)
const canFocus = computed(() => !isZones.value && props.focus !== null && props.viewport() !== null)

// 每次開啟回到預設；原本選的範圍不再可用時退回完整圖
watch(show, (open) => {
  if (!open) return
  state.value = { format: 'png', scope: 'full', scale: 2, background: 'theme', title: true, date: true, legend: true, mask: false, error: null, busy: false }
})

// 依匯出主題解析 style.css 的色彩 token：淺色取 :root，深色再疊上 :root[data-theme='dark']；跟隨主題取目前畫面
function themeColors(theme: 'light' | 'dark'): ThemeColors {
  const values = new Map<string, string>()
  // 建置後的 CSS 可能省略屬性值的引號，因此以規則比對深色選擇器
  const matches = (selector: string) => selector === ':root' || (theme === 'dark' && /^:root\[data-theme=['"]?dark['"]?\]$/.test(selector))
  for (const sheet of Array.from(document.styleSheets)) {
    let rules: CSSRuleList
    try {
      rules = sheet.cssRules
    } catch {
      continue // 跨網域樣式表無法讀取，略過
    }
    for (const rule of Array.from(rules)) {
      // :root 在深色規則之前，後讀到的深色值覆蓋淺色
      if (!(rule instanceof CSSStyleRule) || !matches(rule.selectorText)) continue
      for (const name of Array.from(rule.style)) if (name.startsWith('--')) values.set(name, rule.style.getPropertyValue(name).trim())
    }
  }
  const v = (name: string) => values.get(name) ?? '#888888'
  return {
    ink: v('--ink'),
    inkSoft: v('--ink-soft'),
    paper: v('--paper'),
    panel: v('--panel'),
    line: v('--line'),
    primary: v('--primary'),
    amber: v('--amber'),
    orange: v('--orange'),
    success: v('--success'),
    tapeEdge: v('--tape-edge'),
    tapeWash: v('--tape-wash'),
    track: v('--track'),
  }
}

// 設備圖示轉成 SVG 圖元字串（離線內嵌），結果快取
const iconCache = new Map<string, string>()
function iconSvg(key: string): string | null {
  const entry = DEVICE_ICONS[key as DeviceIconKey]
  if (!entry) return null
  if (!iconCache.has(key)) {
    const el = document.createElement('div')
    const app = createApp({ render: () => h(entry.component) })
    app.mount(el)
    iconCache.set(key, el.querySelector('svg')?.innerHTML ?? '')
    app.unmount()
  }
  return iconCache.get(key) || null
}

// 匯出日期依 HearthIndex 設定的時區（與到期提醒相同），取不到時用瀏覽器時區
async function exportDate(): Promise<string> {
  let timeZone: string | undefined
  try {
    timeZone = (await unwrap(api.GET('/api/notifications/settings'))).timezone
  } catch {
    timeZone = undefined
  }
  return new Date().toLocaleDateString('sv-SE', { timeZone })
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  // 下載開始後釋放本機物件網址
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// 由 SVG 繪製 PNG：倍率作用於整張圖，透明背景保留透明。超出瀏覽器畫布上限或編碼失敗時拋 ExportTooLargeError
async function toPng(svg: string, width: number, height: number, scale: number): Promise<Blob> {
  const size = pngSize(width, height, scale)
  const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }))
  try {
    const img = new Image()
    img.src = url
    await img.decode()
    const canvas = document.createElement('canvas')
    canvas.width = size.width
    canvas.height = size.height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new ExportTooLargeError('無法建立畫布')
    ctx.drawImage(img, 0, 0, size.width, size.height)
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (!blob) throw new ExportTooLargeError('無法編碼 PNG')
    return blob
  } finally {
    URL.revokeObjectURL(url)
  }
}

async function exportImage() {
  state.value.error = null
  state.value.busy = true
  const s = state.value
  const current = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
  const theme = s.background === 'light' || s.background === 'dark' ? s.background : current
  const colors = themeColors(theme)
  const date = await exportDate()
  await document.fonts.ready
  const opts = {
    title: s.title ? `HearthIndex ${props.graphName}` : null,
    date: s.date ? date : null,
    legend: s.legend,
    background: s.background === 'transparent' ? null : colors.paper,
    colors,
    kindLabels: props.kindLabels,
    iconSvg,
    mask: s.mask,
    arrowLegend: props.arrowLegend,
    measure,
  }
  const result = isZones.value
    ? renderZonesSvg(selectZones(props.zones!, s.scope === 'viewport' && props.visibleZones ? props.visibleZones() : null), opts)
    : renderGraphSvg(selectScope(layoutGraph(props.nodes!, props.edges!, measure), s.scope, props.viewport(), props.focus), opts)
  try {
    const blob = s.format === 'svg' ? new Blob([result.svg], { type: 'image/svg+xml' }) : await toPng(result.svg, result.width, result.height, s.scale)
    download(blob, exportFileName(props.graphName, date, s.format))
  } catch (e) {
    if (!(e instanceof ExportTooLargeError)) throw e
    state.value.error = `圖片太大（${result.width}×${result.height}，${s.scale} 倍），瀏覽器無法產生 PNG。請降低倍率，或改選 SVG。`
    return
  } finally {
    state.value.busy = false
  }
  show.value = false
}
</script>

<template>
  <NModal v-model:show="show" preset="card" title="匯出圖片" class="dialog-sm">
    <form @submit.prevent="exportImage">
      <NForm label-placement="top">
        <NFormItem label="格式">
          <NRadioGroup v-model:value="state.format" aria-label="格式">
            <NRadioButton value="png" label="PNG" />
            <NRadioButton value="svg" label="SVG（向量）" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem label="範圍">
          <NRadioGroup v-model:value="state.scope" aria-label="範圍">
            <NRadioButton value="full" :label="isZones ? '完整配置' : '完整圖'" />
            <NRadioButton value="viewport" :label="isZones ? '目前可見區域' : '目前視野'" :disabled="!canViewport" />
            <NRadioButton v-if="!isZones" value="focus" label="聚焦節點與直接關聯" :disabled="!canFocus" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem v-if="state.format === 'png'" label="解析度">
          <NRadioGroup v-model:value="state.scale" aria-label="解析度">
            <NRadioButton v-for="n in [1, 2, 3]" :key="n" :value="n" :label="`${n} 倍`" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem label="背景">
          <NRadioGroup v-model:value="state.background" aria-label="背景">
            <NRadioButton value="theme" label="跟隨主題" />
            <NRadioButton value="light" label="淺色" />
            <NRadioButton value="dark" label="深色" />
            <NRadioButton value="transparent" label="透明" />
          </NRadioGroup>
        </NFormItem>
        <div class="switches">
          <label><NSwitch v-model:value="state.title" size="small" aria-label="標題" />標題</label>
          <label><NSwitch v-model:value="state.date" size="small" aria-label="匯出日期" />匯出日期</label>
          <label><NSwitch v-model:value="state.legend" size="small" aria-label="圖例" />圖例</label>
          <label><NSwitch v-model:value="state.mask" size="small" aria-label="遮蔽 IP、網域與 MAC" />遮蔽 IP、網域與 MAC</label>
        </div>
      </NForm>
      <p class="muted hint">圖片在瀏覽器內產生並直接下載，不會上傳；目前畫面的縮放與位置不變。</p>
      <p v-if="state.error" class="error" role="alert" data-testid="export-error">{{ state.error }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :loading="state.busy">下載</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.switches {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 16px;
}

.switches label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
}

.hint {
  margin: 0 0 12px;
  font-size: var(--text-sm);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
