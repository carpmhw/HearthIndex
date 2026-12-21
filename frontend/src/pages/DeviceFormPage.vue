<script setup lang="ts">
import {
  NButton,
  NCheckbox,
  NDatePicker,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NRadioButton,
  NRadioGroup,
  NSelect,
  NSkeleton,
  NSwitch,
  useMessage,
} from 'naive-ui'
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import DeviceIcon from '../components/DeviceIcon.vue'
import DeviceSequenceNav from '../components/DeviceSequenceNav.vue'
import FormGroup from '../components/FormGroup.vue'
import IconPicker from '../components/IconPicker.vue'
import { useCatalog } from '../composables/useCatalog'
import { useIsMobile } from '../composables/useIsMobile'
import { deviceListSession } from '../deviceListSession'
import { DEVICE_ICONS, type DeviceIconKey } from '../utils/deviceIcons'
import { deviceToForm, duplicateForm, type DeviceFormState } from '../utils/deviceDuplication'
import {
  CONFIDENCE_LABELS,
  POWER_SUPPLY_LABELS,
  PRECISION_LABELS,
  STATUS_LABELS,
  isoDateToTimestamp,
  timestampToIsoDate,
  toOptions,
} from '../utils/format'

type DeviceIn = Schemas['DeviceIn']
type DeviceDetail = Schemas['DeviceDetailOut']
type FieldDefinition = Schemas['FieldDefinition']

// id：編輯對象；sourceId：複製的來源（新增一台，不會修改來源）。兩者皆無時為一般新增
const props = defineProps<{ id?: number; sourceId?: number }>()
const router = useRouter()
const message = useMessage()
const catalog = useCatalog()

const loading = ref(true)
const saving = ref(false)
const fieldError = ref<{ field: string | null; message: string } | null>(null)
const allDevices = ref<Schemas['DeviceOut'][]>([])
const locations = ref<string[]>([])
// 「顯示全部」只是這次填表的切換，不記成偏好
const showAllParents = ref(false)
const showAllPower = ref(false)
// 圖示選擇器預設收起，只顯示目前圖示；33 個選項在手機上很長
const showIconPicker = ref(false)
const isMobile = useIsMobile()
// 複製狀態：目前來源（連續複製時為上一筆剛建立的設備）、來源是否已不存在、網卡結構勾選，以及名稱建議是否因超長而留空
const source = ref<DeviceDetail | null>(null)
const sourceMissing = ref(false)
const copyInterfaces = ref(false)
const nameTooLong = ref(false)

// 手機上可收合的低頻分組；桌面一律展開。只是畫面狀態，換設備時重設為收合
type GroupKey = 'purchase' | 'attributes' | 'other'
const openGroups = reactive<Record<GroupKey, boolean>>({ purchase: false, attributes: false, other: false })

// 後端錯誤欄位所在的可收合分組；其他欄位在預設展開的分組內
const FIELD_GROUPS: Record<string, GroupKey> = {
  purchase_date_precision: 'purchase',
  purchase_date_unavailable: 'purchase',
  purchase_date: 'purchase',
  purchase_source: 'purchase',
  price: 'purchase',
  warranty_expires_on: 'purchase',
  notes: 'other',
}

// 儲存失敗時：展開錯誤所在分組，等畫面更新後把焦點帶到第一個標成錯誤的欄位
async function revealError(field: string | null) {
  if (!field) return
  const key = field.startsWith('attributes.') ? 'attributes' : FIELD_GROUPS[field]
  if (key) openGroups[key] = true
  await nextTick()
  // 先找真正的輸入框：日期、數值欄的外框也帶 tabindex，聚焦外框不會進入輸入狀態；選單沒有輸入框才用可聚焦的選取區
  const blank = document.querySelector('.n-form-item-blank--error')
  const control =
    blank?.querySelector<HTMLElement>('input:not([type="hidden"]), textarea') ?? blank?.querySelector<HTMLElement>('[tabindex="0"]')
  control?.focus()
  control?.scrollIntoView({ block: 'center' })
}

const form = reactive<DeviceFormState>({
  name: '',
  type_id: null,
  installed_in_id: null,
  power_supply: 'unknown',
  power_source_id: null,
  model: '',
  serial_number: '',
  serial_number_reason: null,
  location: '',
  status: 'active',
  purchase_date: null,
  purchase_date_precision: 'unknown',
  purchase_date_unavailable: false,
  purchase_source: '',
  price: null,
  warranty_expires_on: null,
  confidence: 'unknown',
  attributes: {},
  notes: '',
  icon_override: null,
})

onMounted(async () => {
  const [, devices, locs] = await Promise.all([
    catalog.reload(),
    unwrap(api.GET('/api/devices', { params: { query: { include_inactive: true } } })),
    unwrap(api.GET('/api/devices/locations')),
  ])
  allDevices.value = devices
  locations.value = locs
  if (props.id) await loadDevice(props.id)
  if (props.sourceId !== undefined) await loadSource(props.sourceId)
  loading.value = false
})

// 從其他來源的複製網址進入同一個頁面元件時重新讀取；連續複製已先換好來源，不會重複載入。
// 換來源視為重新開始，網卡勾選回到預設
watch(
  () => props.sourceId,
  async (id) => {
    if (id === undefined || id === source.value?.id) return
    copyInterfaces.value = false
    loading.value = true
    await loadSource(id)
    loading.value = false
  },
)

// 「儲存並編輯下一台」會在同一個頁面元件換成另一台，需重新載入表單並清掉上一台的錯誤與展開狀態。
watch(
  () => props.id,
  async (id) => {
    if (!id) return
    fieldError.value = null
    showIconPicker.value = false
    Object.assign(openGroups, { purchase: false, attributes: false, other: false })
    loading.value = true
    await loadDevice(id)
    loading.value = false
  },
)

// 依目前設備把表單填好；尚未改過的欄位也一律覆寫，避免殘留上一台的值。
async function loadDevice(id: number) {
  const d = await unwrap(api.GET('/api/devices/{device_id}', { params: { path: { device_id: id } } }))
  Object.assign(form, deviceToForm(d))
}

// 複製：讀取來源後預填。來源不存在時不顯示表單，避免被當成空白新增送出
async function loadSource(id: number) {
  try {
    prefill(await unwrap(api.GET('/api/devices/{device_id}', { params: { path: { device_id: id } } })))
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 404) throw e
    source.value = null
    sourceMissing.value = true
  }
}

// 以 d 為來源初始化一張複製表單：名稱建議避開所有已載入的名稱（含已淘汰、已轉出與本次新增），
// 並清掉上一張表單的錯誤、展開與圖示選擇器狀態
function prefill(d: DeviceDetail) {
  source.value = d
  sourceMissing.value = false
  Object.assign(form, duplicateForm(d, new Set(allDevices.value.map((x) => x.name))))
  nameTooLong.value = !form.name
  fieldError.value = null
  showIconPicker.value = false
  Object.assign(openGroups, { purchase: false, attributes: false, other: false })
}

// 名稱建議超過上限而留空時的提示；使用者填入名稱後消失
const nameHint = computed(() => (nameTooLong.value && !form.name.trim() ? '自動編號後超過 128 字元，請輸入設備名稱' : undefined))

// 跟隨類型時顯示的圖示；尚未選類型時用一般設備。
const typeIcon = computed<DeviceIconKey>(() => catalog.typeById(form.type_id)?.icon ?? 'generic')
const shownIcon = computed<DeviceIconKey>(() => form.icon_override ?? typeIcon.value)

const definitions = computed<FieldDefinition[]>(() => catalog.typeById(form.type_id)?.field_definitions ?? [])
// 非實體類型（虛擬機、VPS…）的供電跟隨宿主，表單不顯示供電欄位；尚未選類型時照常顯示
const hasOwnPower = computed(() => catalog.typeById(form.type_id)?.is_physical ?? true)

// 把候選設備轉成選項；目前已選的設備即使被篩掉也補回，避免選單只顯示原始 id。
function deviceOptions(candidates: Schemas['DeviceOut'][], currentId: number | null) {
  const others = allDevices.value.filter((d) => d.id !== props.id)
  const current = others.find((d) => d.id === currentId)
  const list = current && !candidates.includes(current) ? [current, ...candidates] : candidates
  return list.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id }))
}

// 安裝於：預設只列可安裝其他設備的類型（主機放元件、跑虛擬機），少見組合用「顯示全部」。
const parentOptions = computed(() => {
  const others = allDevices.value.filter((d) => d.id !== props.id)
  const candidates = showAllParents.value ? others : others.filter((d) => catalog.typeById(d.type_id)?.can_host)
  return deviceOptions(candidates, form.installed_in_id)
})

// 供電設備：只有供電方式為 UPS 時才用，預設只列 UPS 類型（與到期提醒同樣以類型名稱判斷）。
const powerOptions = computed(() => {
  const others = allDevices.value.filter((d) => d.id !== props.id)
  const candidates = showAllPower.value ? others : others.filter((d) => d.type_name === 'UPS')
  return deviceOptions(candidates, form.power_source_id)
})

// 位置選單：列出所有用過的位置；目前值是剛輸入的新位置時也要出現在選項中。
const locationOptions = computed(() => {
  const all = form.location && !locations.value.includes(form.location) ? [form.location, ...locations.value] : locations.value
  return all.map((l) => ({ label: l, value: l }))
})

// 依精確度切換日期元件的粒度：年只選年、月只選年月。
const pickerType = computed(() => ({ day: 'date', month: 'month', year: 'year' })[form.purchase_date_precision as 'day'] as 'date')

// 錯誤訊息只顯示在對應欄位；沒有欄位資訊的錯誤以全域訊息顯示。
function feedback(field: string) {
  return fieldError.value?.field === field ? fieldError.value.message : undefined
}

function status(field: string) {
  return fieldError.value?.field === field ? ('error' as const) : undefined
}

// 組出 API 主體：空字串交給後端轉成未填，日期轉回 YYYY-MM-DD；
// 供電方式不是 UPS 時不送供電設備，避免切換後殘留舊值被後端拒絕。
// 非實體類型一律送出不詳且無供電設備；表單裡原本選的值保留，改回實體類型時仍在。
function payload(): DeviceIn {
  return {
    ...form,
    type_id: form.type_id as number,
    power_supply: hasOwnPower.value ? form.power_supply : 'unknown',
    power_source_id: hasOwnPower.value && form.power_supply === 'ups' ? form.power_source_id : null,
    purchase_date: form.purchase_date_precision === 'unknown' ? null : timestampToIsoDate(form.purchase_date),
    warranty_expires_on: timestampToIsoDate(form.warranty_expires_on),
  }
}

// 目前設備在清單結果中的位置；不在結果中（或新增設備）時為 null，「儲存並編輯下一台」停用。
const position = computed(() => (props.id ? deviceListSession.neighbors(props.id) : null))

// 儲存後前往設備頁；thenNext 在編輯時開啟清單結果中下一台的編輯頁，在複製時以剛建立的設備繼續複製。
// 欄位錯誤標在欄位上，失敗時留在原頁並保留輸入；送出中再次觸發（連按、Enter）直接忽略，只送一次。
async function save(thenNext = false) {
  if (saving.value) return
  fieldError.value = null
  if (!form.type_id) {
    fieldError.value = { field: 'type_id', message: '請選擇類型' }
    await revealError('type_id')
    return
  }
  saving.value = true
  try {
    const body = payload()
    const saved = props.id
      ? await unwrap(api.PUT('/api/devices/{device_id}', { params: { path: { device_id: props.id } }, body }))
      : source.value
        ? await unwrap(
            api.POST('/api/devices/{device_id}/duplicate', {
              params: {
                path: { device_id: source.value.id },
                query: { copy_interfaces: copyInterfaces.value, source_created_at: source.value.created_at },
              },
              body,
            }),
          )
        : await unwrap(api.POST('/api/devices', { body }))
    message.success(props.id ? '已儲存' : '已新增設備')
    if (source.value && thenNext) {
      await continueFrom(saved)
      return
    }
    const next = thenNext ? position.value?.next : null
    router.push(next ? `/devices/${next}/edit` : `/devices/${saved.id}`)
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    // 複製時沒有欄位的 404 代表來源已被刪除：顯示返回清單的提示，表單內容保留
    if (source.value && e.status === 404 && !e.field) {
      sourceMissing.value = true
      return
    }
    fieldError.value = { field: e.field, message: e.message }
    if (!e.field) message.error(e.message)
    await revealError(e.field)
  } finally {
    saving.value = false
  }
}

// 新增並繼續複製：剛建立的設備成為下一筆的來源，加入候選設備、已用名稱與位置選項後只預填一次。
// 網卡勾選只在新來源也有網卡時延續（有勾選時新設備才會有網卡）。網址同步為新來源，重整或取消都回到它
async function continueFrom(saved: DeviceDetail) {
  allDevices.value = [...allDevices.value, saved]
  if (saved.location && !locations.value.includes(saved.location)) locations.value = [...locations.value, saved.location]
  copyInterfaces.value = copyInterfaces.value && saved.interfaces.length > 0
  prefill(saved)
  await router.replace(`/devices/${saved.id}/duplicate`)
  await nextTick()
  const input = document.querySelector<HTMLInputElement>('input[name=name]')
  input?.focus()
  input?.select()
}

// 取消：複製時明確回到目前來源（連續複製後是上一筆剛建立的設備），其他情況回上一頁
function cancel() {
  if (source.value) router.push(`/devices/${source.value.id}`)
  else router.back()
}
</script>

<template>
  <div class="stack">
    <DeviceSequenceNav v-if="id" :device-id="id" />
    <div class="page-head">
      <h1 class="page-title">{{ id ? '編輯設備' : sourceId !== undefined ? '複製設備' : '新增設備' }}</h1>
    </div>
    <NSkeleton v-if="loading" text :repeat="8" />
    <div v-if="!loading && sourceMissing" class="panel source-alert" role="alert">
      <span>找不到來源設備，可能已被刪除。{{ source ? '已填寫的資料仍保留在下方。' : '' }}</span>
      <NButton size="small" @click="router.push('/devices')">返回設備清單</NButton>
    </div>
    <p v-if="!loading && source" class="muted" data-testid="duplicate-source">
      來源：<RouterLink :to="`/devices/${source.id}`">{{ source.name }}</RouterLink>。按下新增才會建立設備；請檢查備註與專屬欄位是否含只屬於來源的資訊。
    </p>
    <form v-if="!loading && (sourceId === undefined || source)" class="panel device-form" @submit.prevent="save()">
      <NForm label-placement="top">
        <!-- 分組順序與新增、編輯相同；手機預設收合購買與保固、類型屬性與其他資訊 -->
        <FormGroup id="fg-basic" title="基本資料">
          <div class="grid basic-fields">
            <NFormItem label="名稱" required :feedback="feedback('name') ?? nameHint" :validation-status="status('name') ?? (nameHint ? 'warning' : undefined)">
              <NInput v-model:value="form.name" placeholder="例：客廳電視" :input-props="{ name: 'name' }" />
            </NFormItem>
            <NFormItem label="類型" required :feedback="feedback('type_id')" :validation-status="status('type_id')">
              <NSelect v-model:value="form.type_id" :options="catalog.typeOptions.value" filterable placeholder="選擇類型" data-testid="type-select" />
            </NFormItem>
            <NFormItem label="狀態">
              <NSelect v-model:value="form.status" :options="toOptions(STATUS_LABELS)" />
            </NFormItem>
            <NFormItem label="資料可信度">
              <NRadioGroup v-model:value="form.confidence">
                <NRadioButton v-for="o in toOptions(CONFIDENCE_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
              </NRadioGroup>
            </NFormItem>
            <NFormItem label="位置">
              <NSelect
                :value="form.location || null"
                :options="locationOptions"
                filterable
                tag
                clearable
                placeholder="選擇或輸入新位置"
                data-testid="location-select"
                @update:value="(v: string | null) => (form.location = v ?? '')"
              />
            </NFormItem>
            <NFormItem label="型號">
              <NInput v-model:value="form.model" :input-props="{ name: 'model' }" />
            </NFormItem>
            <NFormItem label="序號">
              <NInput v-model:value="form.serial_number" :disabled="!!form.serial_number_reason" :input-props="{ name: 'serial_number' }" />
            </NFormItem>
            <NFormItem label="序號狀態" :feedback="feedback('serial_number_reason')" :validation-status="status('serial_number_reason')">
              <div class="picker">
                <NRadioGroup
                  class="serial-status"
                  :value="form.serial_number_reason ?? ''"
                  :disabled="!!form.serial_number.trim()"
                  @update:value="(v: '' | 'unavailable' | 'none') => (form.serial_number_reason = v || null)"
                >
                  <NRadioButton value="" label="填寫或留空" />
                  <NRadioButton value="unavailable" label="無法確認" />
                  <NRadioButton value="none" label="無序號" />
                </NRadioGroup>
                <span v-if="form.serial_number_reason" class="muted">只停止序號提醒，資料可信度需另行確認。</span>
              </div>
            </NFormItem>
          </div>
          <div class="icon-row">
            <span class="icon-label">圖示</span>
            <div class="icon-current">
              <DeviceIcon :icon="shownIcon" :size="22" />
              <span data-testid="icon-current">{{ form.icon_override ? DEVICE_ICONS[form.icon_override].label : `跟隨類型（${DEVICE_ICONS[typeIcon].label}）` }}</span>
              <NButton size="small" @click="showIconPicker = !showIconPicker">{{ showIconPicker ? '收起' : '變更圖示' }}</NButton>
            </div>
            <IconPicker class="icon-picker-spaced" v-if="showIconPicker" v-model="form.icon_override" :follow-icon="typeIcon" />
          </div>
        </FormGroup>

        <FormGroup id="fg-install" title="安裝與供電">
          <div class="grid">
            <NFormItem label="安裝於" :feedback="feedback('installed_in_id')" :validation-status="status('installed_in_id')">
              <div class="picker">
                <NSelect v-model:value="form.installed_in_id" :options="parentOptions" filterable clearable placeholder="例：硬碟裝在哪台 NAS" data-testid="installed-in-select" />
                <NCheckbox v-model:checked="showAllParents" size="small">顯示全部設備</NCheckbox>
              </div>
            </NFormItem>
            <NFormItem v-if="hasOwnPower" label="供電方式">
              <NRadioGroup v-model:value="form.power_supply">
                <NRadioButton v-for="o in toOptions(POWER_SUPPLY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
              </NRadioGroup>
            </NFormItem>
            <NFormItem v-if="hasOwnPower && form.power_supply === 'ups'" label="供電設備" :feedback="feedback('power_source_id')" :validation-status="status('power_source_id')">
              <div class="picker">
                <NSelect v-model:value="form.power_source_id" :options="powerOptions" filterable clearable placeholder="接在哪台 UPS" data-testid="power-source-select" />
                <NCheckbox v-model:checked="showAllPower" size="small">顯示全部設備</NCheckbox>
              </div>
            </NFormItem>
          </div>
        </FormGroup>

        <FormGroup id="fg-purchase" title="購買與保固" :collapsible="isMobile" :open="openGroups.purchase" @toggle="openGroups.purchase = !openGroups.purchase">
          <div class="grid">
            <NFormItem label="購買日精確度" :feedback="feedback('purchase_date_unavailable')" :validation-status="status('purchase_date_unavailable')">
              <div class="picker">
                <NRadioGroup v-model:value="form.purchase_date_precision" :disabled="form.purchase_date_unavailable">
                  <NRadioButton v-for="o in toOptions(PRECISION_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
                </NRadioGroup>
                <NCheckbox
                  v-model:checked="form.purchase_date_unavailable"
                  :disabled="form.purchase_date_precision !== 'unknown'"
                  :aria-disabled="form.purchase_date_precision !== 'unknown'"
                >
                  購買日無法確認
                </NCheckbox>
                <span v-if="form.purchase_date_unavailable" class="muted">只停止提醒這一項，資料可信度需另行確認。</span>
              </div>
            </NFormItem>
            <NFormItem v-if="form.purchase_date_precision !== 'unknown'" label="購買日" :feedback="feedback('purchase_date')" :validation-status="status('purchase_date')">
              <NDatePicker v-model:value="form.purchase_date" :type="pickerType" clearable class="full" />
            </NFormItem>
            <NFormItem label="購買來源">
              <NInput v-model:value="form.purchase_source" placeholder="例：電商、實體店" />
            </NFormItem>
            <NFormItem label="價格" :feedback="feedback('price')" :validation-status="status('price')">
              <NInputNumber v-model:value="form.price" :min="0" clearable class="full" />
            </NFormItem>
            <NFormItem label="保固到期日">
              <NDatePicker v-model:value="form.warranty_expires_on" type="date" clearable class="full" />
            </NFormItem>
          </div>
        </FormGroup>

        <FormGroup
          v-if="definitions.length"
          id="fg-attributes"
          :title="`${catalog.typeById(form.type_id)?.name} 專屬欄位`"
          :collapsible="isMobile"
          :open="openGroups.attributes"
          @toggle="openGroups.attributes = !openGroups.attributes"
        >
          <div class="grid">
            <NFormItem
              v-for="def in definitions"
              :key="def.key"
              :label="def.label"
              :required="def.required"
              :feedback="feedback(`attributes.${def.key}`)"
              :validation-status="status(`attributes.${def.key}`)"
            >
              <NInputNumber
                v-if="def.type === 'number'"
                :value="(form.attributes[def.key] as number | null) ?? null"
                clearable
                class="full"
                @update:value="(v) => (form.attributes[def.key] = v)"
              />
              <NDatePicker
                v-else-if="def.type === 'date'"
                type="date"
                clearable
                class="full"
                :value="isoDateToTimestamp(form.attributes[def.key] as string | null)"
                @update:value="(v: number | null) => (form.attributes[def.key] = timestampToIsoDate(v))"
              />
              <NSwitch
                v-else-if="def.type === 'boolean'"
                :value="(form.attributes[def.key] as boolean | undefined) ?? false"
                @update:value="(v: boolean) => (form.attributes[def.key] = v)"
              />
              <NSelect
                v-else-if="def.type === 'select'"
                :value="(form.attributes[def.key] as string | null) ?? null"
                :options="def.options!.map((o) => ({ label: o, value: o }))"
                clearable
                @update:value="(v: string | null) => (form.attributes[def.key] = v)"
              />
              <NInput v-else :value="(form.attributes[def.key] as string | null) ?? ''" @update:value="(v: string) => (form.attributes[def.key] = v)" />
            </NFormItem>
          </div>
        </FormGroup>

        <FormGroup id="fg-other" title="其他資訊" :collapsible="isMobile" :open="openGroups.other" @toggle="openGroups.other = !openGroups.other">
          <NFormItem label="備註">
            <NInput v-model:value="form.notes" type="textarea" :autosize="{ minRows: 2, maxRows: 8 }" />
          </NFormItem>
        </FormGroup>
      </NForm>
      <!-- 複製網卡結構：只在來源有網卡時出現，張數是開啟表單時的來源網卡數 -->
      <div v-if="source?.interfaces.length" class="copy-interfaces" data-testid="copy-interfaces">
        <NCheckbox v-model:checked="copyInterfaces">同時複製網卡結構（{{ source.interfaces.length }} 張）</NCheckbox>
        <p class="muted">只建立名稱與連線方式相同的新網卡；MAC、IP、接線、連接埠與備註不會複製。</p>
      </div>
      <!-- 手機時黏在視窗底部，捲動長表單仍可儲存；位於表單流的最後，捲到底時不會蓋住最後一個欄位 -->
      <div class="actions" data-testid="form-actions">
        <NButton @click="cancel">取消</NButton>
        <NButton v-if="source" :loading="saving" :disabled="saving" @click="save(true)">新增並繼續複製</NButton>
        <NButton type="primary" attr-type="submit" :loading="saving" :disabled="saving">{{ id ? '儲存' : '新增設備' }}</NButton>
        <NButton v-if="id" :disabled="!position?.next" :loading="saving" @click="save(true)">儲存並編輯下一台</NButton>
      </div>
    </form>
  </div>
</template>

<style scoped>
.icon-picker-spaced {
  margin-top: 12px;
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  column-gap: 24px;
}

.basic-fields {
  align-items: start;
}

/* 最窄的 260px 欄位也要容納三個選項，放大文字時仍允許換行。 */
.serial-status :deep(.n-radio-button) {
  padding-inline: 8px;
}

.picker {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
}

.icon-row {
  margin-bottom: 8px;
}

.icon-label {
  display: block;
  margin-bottom: 8px;
}

.icon-current {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.full {
  width: 100%;
}

/* 來源已不存在：提示與返回清單並排，窄螢幕換行 */
.source-alert {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  border-color: var(--danger);
}

.copy-interfaces {
  margin-top: 8px;
}

.copy-interfaces p {
  margin: 4px 0 0;
  font-size: var(--text-sm);
}

.actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}

/* 手機儲存列：黏在視窗底部（sticky 而非 fixed，仍佔表單最後的位置，捲到底不蓋住欄位）；
   左右延伸到面板邊緣並留安全區。全域 scroll-padding 讓聚焦的欄位停在儲存列上方 */
@media (max-width: 767px) {
  .actions {
    position: sticky;
    bottom: 0;
    z-index: 5;
    margin: 16px -16px -16px;
    padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
    border-top: 1px solid var(--line);
    border-radius: 0 0 var(--radius-panel) var(--radius-panel);
    background: var(--panel);
  }
}
</style>
