<script setup lang="ts">
import { NAlert, NButton, NCheckbox, NInput, NSelect, NStep, NSteps, NTag, useMessage } from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCatalog } from '../composables/useCatalog'
import { useIsMobile } from '../composables/useIsMobile'
import { formatPurchaseDate } from '../utils/format'

type Sheet = Schemas['ParsedSheet'] & { typeId: number | null }
type ImportRow = Schemas['ImportRow']
type Entry = { row: ImportRow; result: Schemas['RowResult'] | null; include: boolean }

const FIELD_LABELS: Record<string, string> = {
  name: '設備名稱',
  mac: 'MAC',
  ip: '保留 IP',
  notes: '備註',
  purchase_date: '購買日',
  purchase_source: '購買來源',
}
const fieldOptions = [{ label: '忽略', value: '' }, ...Object.entries(FIELD_LABELS).map(([value, label]) => ({ label, value }))]

const router = useRouter()
// 四個步驟橫排約需 420px，窄螢幕改直排以免水平溢出
const isMobile = useIsMobile()
const message = useMessage()
const catalog = useCatalog()
const step = ref(1)
const busy = ref(false)
const uploadError = ref('')
const sheets = ref<Sheet[]>([])
const entries = ref<Entry[]>([])
const imported = ref<{ imported: number; skipped: number } | null>(null)

onMounted(() => catalog.reload())

// 上傳 xlsx 由後端解析；openapi-fetch 不處理 multipart，這裡直接用 fetch。
async function upload(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  uploadError.value = ''
  busy.value = true
  const data = new FormData()
  data.append('file', file)
  const response = await fetch('/api/import/excel/parse', { method: 'POST', body: data, credentials: 'same-origin' })
  busy.value = false
  const body = await response.json()
  if (!response.ok) {
    uploadError.value = toApiError(response.status, body).message
    return
  }
  sheets.value = (body as Schemas['ParsedSheet'][]).map((s) => ({ ...s, typeId: s.default_type_id ?? null }))
  step.value = 2
}

// 依每個分頁的欄位對應與類型，把原始儲存格轉成匯入列。
function buildRows(): ImportRow[] {
  return sheets.value.flatMap((sheet) =>
    sheet.rows.map((cells, index) => {
      const row: ImportRow = {
        sheet: sheet.name,
        row_number: sheet.row_numbers[index],
        type_id: sheet.typeId,
        name: '',
        mac: '',
        ip: '',
        notes: '',
        purchase_date: '',
        purchase_source: '',
      }
      sheet.mapping.forEach((field, col) => {
        if (field) (row as Record<string, unknown>)[field] = cells[col]
      })
      return row
    }),
  )
}

// 送後端檢查；沒有問題的列預設勾選匯入，有問題的列一律取消勾選，使用者修正後可重新檢查。
async function check(rows: ImportRow[], previous: Entry[] = []) {
  busy.value = true
  try {
    const results = await unwrap(api.POST('/api/import/excel/preview', { body: { rows } }))
    entries.value = rows.map((row, i) => {
      const ok = results[i].issues.length === 0
      return { row, result: results[i], include: ok && (previous[i]?.include ?? true) }
    })
  } finally {
    busy.value = false
  }
}

async function toPreview() {
  await check(buildRows())
  step.value = 3
}

const recheck = () => check(entries.value.map((e) => e.row), entries.value)

const selected = computed(() => entries.value.filter((e) => e.include))
const blocked = computed(() => selected.value.some((e) => e.result?.issues.length))
// 全選只涵蓋檢查通過的列；有問題的列後端會拒絕，不納入
const passed = computed(() => entries.value.filter((e) => e.result?.issues.length === 0))
const allPassedSelected = computed(() => passed.value.length > 0 && passed.value.every((e) => e.include))
const somePassedSelected = computed(() => !allPassedSelected.value && passed.value.some((e) => e.include))

// 表頭勾選框：已全選時全部取消，否則全部勾選，與一般表格的全選慣例一致。
function toggleAllPassed() {
  const next = !allPassedSelected.value
  for (const e of passed.value) e.include = next
}

// 確認匯入：後端在單一交易內寫入；資料在預覽後被改動時回 409，要求重新檢查。
async function commit() {
  busy.value = true
  try {
    const result = await unwrap(api.POST('/api/import/excel/commit', { body: { rows: selected.value.map((e) => e.row) } }))
    imported.value = { imported: result.imported, skipped: entries.value.length - result.imported }
    step.value = 4
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.message)
    await recheck()
  } finally {
    busy.value = false
  }
}

</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">匯入 Excel</h1>
    </div>
    <NSteps :current="step" size="small" :vertical="isMobile" class="steps">
      <NStep title="上傳檔案" />
      <NStep title="欄位對應" />
      <NStep title="預覽與修正" />
      <NStep title="完成" />
    </NSteps>

    <section v-if="step === 1" class="panel">
      <p>選擇現有的 .xlsx 檔（上限 10 MB）。每個分頁的第一列需為標題列，分頁名稱會用來判斷設備類型。</p>
      <label class="file">
        <input type="file" accept=".xlsx" :disabled="busy" data-testid="xlsx-input" @change="upload" />
      </label>
      <p v-if="uploadError" class="error" role="alert">{{ uploadError }}</p>
    </section>

    <template v-if="step === 2">
      <section v-for="sheet in sheets" :key="sheet.name" class="panel" :data-testid="`sheet-${sheet.name}`">
        <div class="sheet-head">
          <h2 class="section-title">分頁：{{ sheet.name }}（{{ sheet.rows.length }} 列）</h2>
          <label class="sheet-type">
            設備類型
            <NSelect v-model:value="sheet.typeId" data-control-label="設備類型" :options="catalog.typeOptions.value" filterable clearable placeholder="可在預覽中逐列指定" class="type-select" />
          </label>
        </div>
        <div class="mapping">
          <label v-for="(header, col) in sheet.headers" :key="col" class="map-item">
            <span class="muted">{{ header || `第 ${col + 1} 欄` }}</span>
            <NSelect :value="sheet.mapping[col] ?? ''" :data-control-label="`${header || `第 ${col + 1} 欄`} 對應欄位`" :options="fieldOptions" size="small" @update:value="(v: string) => (sheet.mapping[col] = v || null)" />
          </label>
        </div>
      </section>
      <div class="actions">
        <NButton @click="step = 1">重新選檔</NButton>
        <NButton type="primary" :loading="busy" @click="toPreview">產生預覽</NButton>
      </div>
    </template>

    <template v-if="step === 3">
      <NAlert type="info" :bordered="false">
        有問題的列預設不匯入。可直接修改名稱、類型、MAC、IP 後按「重新檢查」，或保持不勾選以略過。
      </NAlert>
      <div class="panel table-scroll preview-wrap">
        <table class="data-table preview" data-testid="preview-table">
          <thead>
            <tr>
              <th>
                <span class="select-all">
                  <NCheckbox
                    :checked="allPassedSelected"
                    :indeterminate="somePassedSelected"
                    :disabled="passed.length === 0"
                    aria-label="全選檢查通過的列"
                    @update:checked="toggleAllPassed"
                  />
                  匯入
                </span>
              </th>
              <th>分頁／列</th><th>名稱</th><th>類型</th><th>MAC</th><th>IP</th><th>購買日</th><th>問題</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(e, i) in entries" :key="i" :class="{ bad: e.result?.issues.length }">
              <td><NCheckbox v-model:checked="e.include" :disabled="!!e.result?.issues.length" :aria-label="`匯入 ${e.row.name}`" /></td>
              <td class="muted nowrap">{{ e.row.sheet }} #{{ e.row.row_number }}</td>
              <td><NInput v-model:value="e.row.name" size="small" class="cell-input" :data-control-label="`${e.row.sheet} 第 ${e.row.row_number} 列名稱`" /></td>
              <td>
                <NSelect v-model:value="e.row.type_id" :data-control-label="`${e.row.sheet} 第 ${e.row.row_number} 列類型`" :options="catalog.typeOptions.value" size="small" filterable class="cell-select" :placeholder="'需指定類型'" />
              </td>
              <td><NInput v-model:value="e.row.mac" size="small" class="cell-input mono-input" :data-control-label="`${e.row.sheet} 第 ${e.row.row_number} 列 MAC`" /></td>
              <td><NInput v-model:value="e.row.ip" size="small" class="cell-input mono-input" :data-control-label="`${e.row.sheet} 第 ${e.row.row_number} 列 IP`" /></td>
              <td class="nowrap">
                <template v-if="e.result && e.result.purchase_date_precision !== 'unknown'">{{ formatPurchaseDate(e.result.purchase_date, e.result.purchase_date_precision) }}</template>
                <span v-else class="muted">不詳</span>
              </td>
              <td>
                <NTag v-for="issue in e.result?.issues" :key="issue.code" size="small" type="error" :bordered="false" class="issue">{{ issue.message }}</NTag>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="actions">
        <span class="muted">將匯入 {{ selected.length }} 列、略過 {{ entries.length - selected.length }} 列</span>
        <NButton :loading="busy" @click="recheck">重新檢查</NButton>
        <NButton type="primary" :loading="busy" :disabled="blocked || selected.length === 0" @click="commit">確認匯入</NButton>
      </div>
    </template>

    <section v-if="step === 4 && imported" class="panel" data-testid="import-result">
      <h2 class="section-title">已匯入 {{ imported.imported }}、略過 {{ imported.skipped }}</h2>
      <p class="muted">匯入的設備資料可信度都設為「推估」，會出現在待補資料清單中，方便逐台確認。</p>
      <div class="actions start">
        <NButton type="primary" @click="router.push('/devices')">查看設備</NButton>
        <NButton @click="router.push('/devices/pending')">查看待補資料</NButton>
      </div>
    </section>
  </div>
</template>

<style scoped>
.steps {
  max-width: 720px;
}

.file input {
  font: inherit;
}

.sheet-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.sheet-type {
  display: flex;
  align-items: center;
  gap: 8px;
}

.type-select {
  width: 200px;
}

.mapping {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
}

.map-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--text-sm);
}

/* 預覽表沿用全域 .data-table；表格貼齊面板邊緣，欄位多時在面板內橫向捲動 */
.preview-wrap {
  padding: 0;
}

.preview {
  min-width: 980px;
}

.preview td {
  vertical-align: middle;
}

.preview tr.bad {
  background: var(--row-bad);
}

.select-all {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}

.cell-select {
  min-width: 130px;
}

/* 名稱、MAC、IP 需看得到完整內容才能修正；寬度不足時由外層面板橫向捲動 */
.cell-input {
  min-width: 140px;
}

.mono-input {
  min-width: 170px;
  font-family: var(--font-mono);
}

.nowrap {
  white-space: nowrap;
}

.issue {
  margin: 2px;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
}

.actions.start {
  justify-content: flex-start;
}
</style>
