<script setup lang="ts">
import {
  NButton,
  NDatePicker,
  NDynamicTags,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NSelect,
  NSkeleton,
  NSwitch,
  NTag,
  NTimePicker,
  useDialog,
  useMessage,
} from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { RENEWAL_KIND_LABELS, describeDays, isoDateToTimestamp, timestampToIsoDate, toOptions } from '../utils/format'

type Renewal = Schemas['RenewalOut']
type Kind = Renewal['kind']

const message = useMessage()
const dialog = useDialog()
const items = ref<Renewal[] | null>(null)
const kind = ref<Kind | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const settings = ref<Schemas['ReminderSettingsIO'] | null>(null)

const DEFAULT_DAYS: Record<Kind, number[]> = { domain: [30, 7], vps: [14, 3], certificate: [14], subscription: [7] }

// 載入清單（依類型篩選）。
async function load() {
  items.value = await unwrap(api.GET('/api/renewals', { params: { query: { kind: kind.value ?? undefined } } }))
}

watch(kind, load)
onMounted(async () => {
  await load()
  const [list, s] = await Promise.all([
    unwrap(api.GET('/api/devices', { params: { query: { include_inactive: true } } })),
    unwrap(api.GET('/api/reminders/settings')),
  ])
  devices.value = list
  settings.value = s
})

// 新增與編輯共用表單；提醒天數以字串標籤輸入，留空時依類型帶預設值。
const form = reactive({
  show: false,
  id: null as number | null,
  name: '',
  kind: 'domain' as Kind,
  device_id: null as number | null,
  due_date: null as number | null,
  cost: null as number | null,
  currency: 'TWD',
  reminder_days: [] as string[],
  auto_renew: false,
  notes: '',
  error: '',
})

function open(item: Renewal | null) {
  Object.assign(form, {
    show: true,
    id: item?.id ?? null,
    name: item?.name ?? '',
    kind: item?.kind ?? 'domain',
    device_id: item?.device?.id ?? null,
    due_date: isoDateToTimestamp(item?.due_date),
    cost: item?.cost ?? null,
    currency: item?.currency ?? 'TWD',
    reminder_days: (item?.reminder_days ?? DEFAULT_DAYS.domain).map(String),
    auto_renew: item?.auto_renew ?? false,
    notes: item?.notes ?? '',
    error: '',
  })
}

// 新增時切換類型，提醒天數跟著換成該類型的預設值。
function onKindChange(value: Kind) {
  if (!form.id) form.reminder_days = DEFAULT_DAYS[value].map(String)
}

async function save() {
  const days = form.reminder_days.map(Number)
  if (days.some((d) => !Number.isInteger(d) || d < 1 || d > 365)) {
    form.error = '提醒天數需為 1–365 的整數'
    return
  }
  const body = {
    name: form.name,
    kind: form.kind,
    device_id: form.device_id,
    due_date: timestampToIsoDate(form.due_date) as string,
    cost: form.cost,
    currency: form.currency || null,
    reminder_days: days.length ? days : null,
    auto_renew: form.auto_renew,
    notes: form.notes,
  }
  try {
    if (form.id) await unwrap(api.PUT('/api/renewals/{renewal_id}', { params: { path: { renewal_id: form.id } }, body }))
    else await unwrap(api.POST('/api/renewals', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    form.error = e.message
    return
  }
  form.show = false
  await load()
}

function remove(item: Renewal) {
  dialog.warning({
    title: '刪除到期項目',
    content: `確定刪除「${item.name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/renewals/{renewal_id}', { params: { path: { renewal_id: item.id } } }))
      await load()
    },
  })
}

const deviceOptions = computed(() => devices.value.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id })))

// 提醒設定：天數以標籤輸入，檢查時間以時間選擇器輸入（HH:MM）。
const settingsDays = reactive({ warranty: [] as string[], battery: [] as string[] })
watch(settings, (s) => {
  if (!s) return
  settingsDays.warranty = s.warranty_days.map(String)
  settingsDays.battery = s.battery_days.map(String)
})

async function saveSettings() {
  if (!settings.value) return
  try {
    settings.value = await unwrap(
      api.PUT('/api/reminders/settings', {
        body: { ...settings.value, warranty_days: settingsDays.warranty.map(Number), battery_days: settingsDays.battery.map(Number) },
      }),
    )
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    message.error(e.code === 'validation_error' ? '提醒天數需為 1–365 的整數，至少一個' : e.message)
    return
  }
  message.success('已儲存提醒設定')
}
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">到期項目</h1>
      <NButton type="primary" @click="open(null)">新增到期項目</NButton>
    </div>
    <p class="muted">網域、VPS、憑證與訂閱的到期日。系統每天檢查，依提前天數透過 Telegram 提醒。</p>

    <div class="filters">
      <NSelect v-model:value="kind" :options="toOptions(RENEWAL_KIND_LABELS)" data-control-label="類型" placeholder="全部類型" clearable class="kind-filter" />
    </div>

    <NSkeleton v-if="!items" text :repeat="4" />
    <div v-else-if="items.length === 0 && kind" class="panel muted">查無這個類型的到期項目，請改選其他類型或清除篩選。</div>
    <div v-else-if="items.length === 0" class="panel muted">還沒有到期項目。</div>
    <ul v-else class="panel list" data-testid="renewal-list">
      <li v-for="item in items" :key="item.id">
        <div class="main">
          <button class="name name-edit" @click="open(item)">{{ item.name }}</button>
          <NTag size="small" :bordered="false">{{ item.kind_label }}</NTag>
          <NTag v-if="item.auto_renew" size="small" type="info" :bordered="false">自動續約</NTag>
          <RouterLink v-if="item.device" :to="`/devices/${item.device.id}`" class="muted">{{ item.device.name }}</RouterLink>
        </div>
        <div class="due">
          <span>{{ item.due_date }}</span>
          <span class="days" :class="{ overdue: item.days_left < 0, soon: item.days_left >= 0 && item.days_left <= 30 }">{{ describeDays(item.days_left) }}</span>
          <span v-if="item.cost !== null" class="muted">{{ item.cost }} {{ item.currency }}</span>
          <NButton size="tiny" quaternary type="error" @click="remove(item)">刪除</NButton>
        </div>
      </li>
    </ul>

    <section v-if="settings" class="panel" aria-labelledby="reminder-settings">
      <h2 id="reminder-settings" class="section-title">提醒設定</h2>
      <NForm label-placement="top">
        <div class="grid">
          <NFormItem label="設備保固提前提醒（天）"><NDynamicTags v-model:value="settingsDays.warranty" /></NFormItem>
          <NFormItem label="UPS 電池提前提醒（天）"><NDynamicTags v-model:value="settingsDays.battery" /></NFormItem>
          <NFormItem label="UPS 電池壽命（年）">
            <NInputNumber v-model:value="settings.battery_life_years" :min="1" :max="10" class="narrow" />
          </NFormItem>
          <NFormItem label="每日檢查時間">
            <NTimePicker
              :formatted-value="settings.daily_check_time"
              value-format="HH:mm"
              format="HH:mm"
              @update:formatted-value="(v: string | null) => settings && v && (settings.daily_check_time = v)"
            />
          </NFormItem>
        </div>
      </NForm>
      <div class="actions"><NButton @click="saveSettings">儲存提醒設定</NButton></div>
    </section>

    <NModal v-model:show="form.show" preset="card" :title="form.id ? '編輯到期項目' : '新增到期項目'" class="dialog-md">
      <form @submit.prevent="save">
        <NForm label-placement="top">
          <NFormItem label="名稱"><NInput v-model:value="form.name" placeholder="例：example.com" :input-props="{ name: 'renewal-name' }" /></NFormItem>
          <div class="two">
            <NFormItem label="類型">
              <NSelect v-model:value="form.kind" :options="toOptions(RENEWAL_KIND_LABELS)" @update:value="onKindChange" />
            </NFormItem>
            <NFormItem label="到期日">
              <NDatePicker v-model:value="form.due_date" type="date" class="full" data-testid="renewal-due" />
            </NFormItem>
          </div>
          <NFormItem label="提前提醒（天）"><NDynamicTags v-model:value="form.reminder_days" /></NFormItem>
          <NFormItem label="關聯設備"><NSelect v-model:value="form.device_id" :options="deviceOptions" filterable clearable /></NFormItem>
          <div class="two">
            <NFormItem label="費用"><NInputNumber v-model:value="form.cost" :min="0" clearable class="full" /></NFormItem>
            <NFormItem label="幣別"><NInput v-model:value="form.currency" /></NFormItem>
          </div>
          <NFormItem label="自動續約"><NSwitch v-model:value="form.auto_renew" /></NFormItem>
          <NFormItem label="備註"><NInput v-model:value="form.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
        </NForm>
        <p v-if="form.error" class="error" role="alert">{{ form.error }}</p>
        <div class="actions">
          <NButton type="primary" attr-type="submit" :disabled="!form.name.trim() || !form.due_date">儲存到期項目</NButton>
        </div>
      </form>
    </NModal>
  </div>
</template>

<style scoped>
.kind-filter {
  width: 180px;
}

.list {
  list-style: none;
  margin: 0;
}

.list li {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 16px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}

.list li:last-child {
  border-bottom: 0;
}

.main,
.due {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.name {
  background: none;
  border: 0;
  padding: 0;
  font: inherit;
  font-weight: 600;
  color: var(--primary);
  cursor: pointer;
}

.days {
  font-weight: 600;
}

.days.soon {
  color: var(--amber-ink);
}

.days.overdue {
  color: var(--danger);
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  column-gap: 24px;
}

.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.narrow {
  width: 140px;
}

.full {
  width: 100%;
}

.actions {
  display: flex;
  justify-content: flex-end;
}
</style>
