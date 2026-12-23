<script setup lang="ts">
import { NButton, NForm, NFormItem, NModal, NRadio, NRadioGroup, NSelect, useMessage } from 'naive-ui'
import { computed, nextTick, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { POWER_SUPPLY_LABELS, STATUS_LABELS, toOptions } from '../utils/format'

type Device = Schemas['DeviceOut']
type Row = Schemas['BatchRow']
type Action = 'location' | 'clear' | 'ups' | 'status'

// 對所選設備做一種批次更新：先由後端預覽逐台差異，使用者確認後才整批寫入。
// 判定規則都在後端；任何一台失效時整批不寫入，必須重新預覽。
const props = defineProps<{ devices: Device[]; locations: string[] }>()
const show = defineModel<boolean>('show', { required: true })
// updated：已寫入；stale：清單資料已過時，關閉後需要重查；closed：關閉動畫結束，焦點可以交還頁面
const emit = defineEmits<{ updated: []; stale: []; closed: [] }>()
const message = useMessage()

// 清除位置獨立成一項，避免忘了填位置就把整批清空
const ACTION_LABELS: Record<Action, string> = { location: '設定位置', clear: '清除位置', ups: '指定 UPS', status: '變更狀態' }

// 開啟當下的選取。清單之後才重查完成或更新後清空選取時，預覽與套用的對象不能跟著變
const targets = ref<Device[]>([])
const action = ref<Action>('location')
const location = ref<string | null>(null)
const upsId = ref<number | null>(null)
const status = ref<Device['status'] | null>(null)
const upsDevices = ref<Device[] | null>(null)
const rows = ref<Row[] | null>(null)
const error = ref('')
const busy = ref(false)
const stale = ref(false)
const previewList = ref<HTMLElement | null>(null)
const previewButton = ref<{ $el: HTMLElement } | null>(null)

// 每次開啟都從空白開始；關閉時若曾發現設備有變動，通知清單重查
watch(show, (open) => {
  if (!open) {
    if (stale.value) emit('stale')
    return
  }
  targets.value = props.devices
  action.value = 'location'
  location.value = upsId.value = status.value = null
  upsDevices.value = rows.value = null
  error.value = ''
  stale.value = false
})

// 預覽只對當時的條件有效，條件一改就作廢
watch([action, location, upsId, status], () => {
  rows.value = null
  error.value = ''
})

// 選到「指定 UPS」才載入候選；只列使用中與閒置的 UPS 類型，其他類型的供電設備請用單筆編輯
watch(action, async (next) => {
  if (next !== 'ups' || upsDevices.value) return
  try {
    upsDevices.value = (await unwrap(api.GET('/api/devices'))).filter((d) => d.type_name === 'UPS')
  } catch (e) {
    error.value = errorText(e)
  }
})

// 對話框與 API 的邊界：連線失敗也要留在畫面上。已刪除的設備後端查不到名稱，只回 #ID，補上勾選時的名稱
function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return '無法連線到伺服器'
  const unnamed = targets.value.filter((d) => e.conflicts.some((c) => c.id === d.id && c.name === null)).slice(0, 5)
  return unnamed.length ? `${e.message}（${unnamed.map((d) => `#${d.id} 是「${d.name}」`).join('、')}）` : e.message
}

// 目前條件對應的操作與新值；還沒填完時為 null，不能預覽
const change = computed(() => {
  switch (action.value) {
    case 'location':
      return location.value?.trim() ? { operation: 'location' as const, value: location.value } : null
    case 'clear':
      return { operation: 'location' as const, value: null }
    case 'ups':
      return upsId.value === null ? null : { operation: 'ups' as const, value: upsId.value }
    case 'status':
      return status.value === null ? null : { operation: 'status' as const, value: status.value }
  }
})

// 無法修改的排在最前面，設備多時不必捲動尋找
const sortedRows = computed(() => [...(rows.value ?? [])].sort((a, b) => Number(b.errors.length > 0) - Number(a.errors.length > 0)))
const blocked = computed(() => (rows.value ?? []).filter((r) => r.errors.length > 0).length)
const changed = computed(() => (rows.value ?? []).filter((r) => r.changed && r.errors.length === 0).length)

// 取得逐台差異；設備已刪除或被取代時，記下清單需要重查
async function preview() {
  if (!change.value) return
  busy.value = true
  error.value = ''
  rows.value = null
  try {
    const body = { targets: targets.value.map((d) => ({ id: d.id, created_at: d.created_at })), ...change.value }
    rows.value = await unwrap(api.POST('/api/devices/batch/preview', { body }))
    if (rows.value.some((r) => r.name === null)) stale.value = true
  } catch (e) {
    error.value = errorText(e)
  } finally {
    busy.value = false
  }
  await restoreFocus()
}

// 送出期間按鈕停用或被移除，焦點會掉到頁面最外層；完成後移到預覽結果，沒有預覽時移到預覽按鈕
async function restoreFocus() {
  await nextTick()
  ;(previewList.value ?? previewButton.value?.$el)?.focus()
}

// Naive 在對話框卸載時才還原焦點，比 after-leave 晚一次畫面更新；等它處理完再讓頁面判斷焦點是否遺失
async function onAfterLeave() {
  await nextTick()
  emit('closed')
}

// 帶著預覽時的原值送出；失敗代表預覽已過時，清掉預覽讓使用者重新確認。
// 斷線時後端可能已經寫入，不能說成沒有更新，重新預覽才看得到實際內容
async function apply() {
  if (!change.value || !rows.value) return
  busy.value = true
  error.value = ''
  try {
    // 預覽結果的順序與送出的設備相同
    const body = { targets: rows.value.map((r, i) => ({ id: r.id, created_at: targets.value[i].created_at, before: r.before })), ...change.value }
    const { updated } = await unwrap(api.POST('/api/devices/batch/apply', { body }))
    stale.value = false
    show.value = false
    message.success(`已更新 ${updated} 台設備`)
    emit('updated')
  } catch (e) {
    error.value = e instanceof ApiError ? errorText(e) : '無法連線到伺服器，無法確認是否已寫入，請重新預覽'
    rows.value = null
    stale.value = true
  } finally {
    busy.value = false
  }
  if (show.value) await restoreFocus()
}

// 原值與新值的顯示文字
function valueText(value: Row['before']): string {
  if (value === null) return '未設定'
  if (typeof value === 'string') return action.value === 'status' ? STATUS_LABELS[value] : value
  const supply = POWER_SUPPLY_LABELS[value.power_supply]
  return value.power_source_name ? `${supply}（${value.power_source_name}）` : supply
}

// 已不存在的設備沒有名稱，用勾選時的名稱辨識
function rowName(row: Row): string {
  return row.name ?? targets.value.find((d) => d.id === row.id)?.name ?? `#${row.id}`
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="`批次更新 ${targets.length} 台設備`" class="dialog-md" :closable="!busy" :mask-closable="!busy" :close-on-esc="!busy" @after-leave="onAfterLeave">
    <form @submit.prevent="preview">
      <NForm label-placement="top" :disabled="busy">
        <NFormItem label="操作">
          <NRadioGroup v-model:value="action" name="batch-action">
            <div class="choices">
              <NRadio v-for="(label, key) in ACTION_LABELS" :key="key" :value="key" :label="label" />
            </div>
          </NRadioGroup>
        </NFormItem>
        <NFormItem v-if="action === 'location'" label="新位置">
          <NSelect
            v-model:value="location"
            :options="locations.map((l) => ({ label: l, value: l }))"
            filterable
            tag
            clearable
            placeholder="選擇或輸入新位置"
            data-testid="batch-location"
          />
        </NFormItem>
        <NFormItem v-else-if="action === 'ups'" label="供電設備">
          <NSelect
            v-model:value="upsId"
            :options="(upsDevices ?? []).map((d) => ({ label: d.name, value: d.id }))"
            :loading="!upsDevices && !error"
            filterable
            placeholder="接在哪台 UPS"
            data-testid="batch-ups"
          />
        </NFormItem>
        <NFormItem v-else-if="action === 'status'" label="新狀態">
          <NSelect v-model:value="status" :options="toOptions(STATUS_LABELS)" placeholder="選擇狀態" data-testid="batch-status" />
        </NFormItem>
      </NForm>

      <p class="summary" role="status">
        <template v-if="rows">
          將變更 {{ changed }} 台，不變 {{ rows.length - changed - blocked }} 台<template v-if="blocked">，<strong class="bad">無法修改 {{ blocked }} 台</strong>。請取消後調整選取，再重新預覽</template>。
        </template>
        <template v-else-if="action === 'ups'">會同時把供電方式改為 UPS。</template>
      </p>
      <ul v-if="rows" ref="previewList" class="rows" tabindex="0" aria-label="批次更新預覽" data-testid="batch-preview">
        <li v-for="row in sortedRows" :key="row.id" :class="{ blocked: row.errors.length > 0 }">
          <div class="row-head">
            <span class="name">{{ rowName(row) }}</span>
            <span v-if="row.errors.length" class="bad">無法修改</span>
            <span v-else-if="row.changed" class="will">將變更</span>
            <span v-else class="muted">不變</span>
          </div>
          <div v-if="row.errors.length" class="bad detail">{{ row.errors.map((e) => e.message).join('；') }}</div>
          <div v-else class="detail"><span class="muted">原值</span> {{ valueText(row.before) }} <span class="muted next">新值</span> {{ valueText(row.after) }}</div>
        </li>
      </ul>
      <p v-if="error" class="error" role="alert">{{ error }}</p>

      <div class="actions">
        <NButton :disabled="busy" @click="show = false">取消</NButton>
        <NButton ref="previewButton" attr-type="submit" :type="rows ? 'default' : 'primary'" :disabled="!change || busy" :loading="busy && !rows">{{ rows || stale ? '重新預覽' : '預覽' }}</NButton>
        <NButton v-if="rows" type="primary" :disabled="blocked > 0 || changed === 0 || busy" :loading="busy" @click="apply">確認更新 {{ changed }} 台</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.summary {
  margin: 0 0 8px;
  font-size: var(--text-sm);
}

.bad {
  color: var(--danger);
}

.will {
  color: var(--primary);
}

/* 設備多時只捲動預覽清單，確認按鈕維持在視窗內 */
.rows {
  list-style: none;
  margin: 0 0 12px;
  padding: 0;
  max-height: 40vh;
  overflow-y: auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
}

.rows li {
  padding: 8px 12px;
}

.rows li + li {
  border-top: 1px solid var(--line);
}

.rows .blocked {
  background: var(--row-bad);
}

.row-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: var(--text-sm);
}

.row-head > :last-child {
  flex: none;
}

.name {
  min-width: 0;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.detail {
  font-size: var(--text-sm);
  overflow-wrap: anywhere;
}

.next {
  margin-left: 12px;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}
</style>
