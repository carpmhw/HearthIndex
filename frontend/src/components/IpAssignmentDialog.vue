<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { computed, reactive, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { IP_KIND_LABELS, toOptions } from '../utils/format'

type Assignment = Schemas['IpAssignmentOut']

// 新增或編輯 IP 配置：可依設備類型建議下一個可用 IP，輸入時即時檢查是否重複與所屬分區。
const props = defineProps<{
  interfaceId: number
  typeId: number
  assignment: Assignment | null
}>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [] }>()

const form = reactive({ ip: '', kind: 'dhcp_reservation' as Assignment['kind'], notes: '' })
const check = ref<Schemas['IpCheck'] | null>(null)
const error = ref<{ field: string | null; message: string } | null>(null)
const saving = ref(false)
const suggesting = ref(false)
const networks = ref<Schemas['NetworkOut'][]>([])
const zoneId = ref<number | null>(null)
const needZone = ref(false)

// 開啟時重設表單並載入網段（分區選單用）。
watch(show, async (open) => {
  if (!open) return
  Object.assign(form, {
    ip: props.assignment?.ip ?? '',
    kind: props.assignment?.kind ?? 'dhcp_reservation',
    notes: props.assignment?.notes ?? '',
  })
  check.value = null
  error.value = null
  needZone.value = false
  zoneId.value = null
  networks.value = await unwrap(api.GET('/api/networks'))
})

const zoneOptions = computed(() =>
  networks.value.map((n) => ({
    type: 'group' as const,
    label: n.name,
    key: `n${n.id}`,
    children: n.zones.map((z) => ({ label: `${z.name}（${z.range_label}，可用 ${z.size - z.used}）`, value: z.id })),
  })),
)

let timer: number | undefined
// IP 輸入防抖後檢查重複與分區。
watch(
  () => form.ip,
  (ip) => {
    window.clearTimeout(timer)
    if (!ip.trim()) {
      check.value = null
      return
    }
    timer = window.setTimeout(async () => {
      check.value = await unwrap(
        api.GET('/api/ip-assignments/check', { params: { query: { ip, exclude_id: props.assignment?.id } } }),
      )
    }, 300)
  },
)

// 依類型（或使用者指定的分區）取得建議 IP；類型沒有對應分區時改為要求選擇分區。
async function suggest() {
  suggesting.value = true
  error.value = null
  try {
    const result = await unwrap(
      api.GET('/api/ip-suggestions', { params: { query: zoneId.value ? { zone_id: zoneId.value } : { type_id: props.typeId } } }),
    )
    form.ip = result.ip
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    if (e.code === 'zone_required' || e.code === 'network_required') needZone.value = true
    error.value = { field: 'ip', message: e.message }
  } finally {
    suggesting.value = false
  }
}

const ipFeedback = computed(() => {
  if (error.value?.field === 'ip') return error.value.message
  if (!check.value) return undefined
  if (!check.value.valid) return 'IP 格式不正確'
  if (!check.value.network_id) return '沒有任何網段包含此 IP'
  if (check.value.conflict) return `已被「${check.value.conflict.device_name}」使用`
  return `${check.value.network_name}${check.value.zone_name ? `，${check.value.zone_name}分區` : '，不在任何分區'}`
})
const ipStatus = computed(() =>
  error.value?.field === 'ip' || (check.value && (!check.value.valid || !check.value.network_id || check.value.conflict)) ? 'error' : undefined,
)

// 儲存 IP 配置。
async function save() {
  saving.value = true
  error.value = null
  try {
    if (props.assignment) {
      await unwrap(api.PUT('/api/ip-assignments/{assignment_id}', { params: { path: { assignment_id: props.assignment.id } }, body: form }))
    } else {
      await unwrap(api.POST('/api/interfaces/{interface_id}/ip-assignments', { params: { path: { interface_id: props.interfaceId } }, body: form }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    error.value = { field: e.field ?? 'ip', message: e.message }
    return
  } finally {
    saving.value = false
  }
  show.value = false
  emit('saved')
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="assignment ? '編輯 IP' : '新增 IP'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem v-if="needZone" label="分區">
          <NSelect v-model:value="zoneId" :options="zoneOptions" placeholder="此類型沒有對應分區，請選擇" />
        </NFormItem>
        <NFormItem label="IP 位址" :feedback="ipFeedback" :validation-status="ipStatus">
          <div class="ip-row">
            <NInput v-model:value="form.ip" placeholder="192.168.50.x" :input-props="{ name: 'ip', inputmode: 'decimal' }" />
            <NButton :loading="suggesting" @click="suggest">建議 IP</NButton>
          </div>
        </NFormItem>
        <NFormItem label="類型">
          <NRadioGroup v-model:value="form.kind">
            <NRadioButton v-for="o in toOptions(IP_KIND_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem label="備註">
          <NInput v-model:value="form.notes" />
        </NFormItem>
      </NForm>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :loading="saving">儲存 IP</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.dialog {
  width: min(480px, calc(100vw - 24px));
}

.ip-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
