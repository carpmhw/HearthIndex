<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NInputNumber, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { DEPLOY_LABELS, EXPOSURE_LABELS, toOptions } from '../utils/format'

type Service = Schemas['ServiceOut']

// 新增或編輯服務；公開網址只有「直接開 Port」時才可手動填，Tunnel 的公開網址由 Tunnel 紀錄帶入。
const props = defineProps<{ service: Service | null; devices: Schemas['DeviceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Service] }>()

// 表單狀態用 ref 而非 reactive：此元件以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  name: '',
  host_device_id: null as number | null,
  port: null as number | null,
  deploy_method: 'docker' as Service['deploy_method'],
  exposure: 'none' as Service['exposure'],
  direct_public_url: '',
  backup_method: '',
  monitor_url: '',
  notes: '',
  error: null as { field: string | null; message: string } | null,
})

// 開啟時以目前服務（或空白）重設表單。
watch(show, (open) => {
  if (!open) return
  const s = props.service
  Object.assign(state.value, {
    name: s?.name ?? '',
    host_device_id: s?.host.id ?? null,
    port: s?.port ?? null,
    deploy_method: s?.deploy_method ?? 'docker',
    exposure: s?.exposure ?? 'none',
    direct_public_url: s?.direct_public_url ?? '',
    backup_method: s?.backup_method ?? '',
    monitor_url: s?.monitor_url ?? '',
    notes: s?.notes ?? '',
    error: null,
  })
})

const hostOptions = computed(() => props.devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id })))

function feedback(field: string) {
  return state.value.error?.field === field ? state.value.error.message : undefined
}

// 儲存；空白網址送 null，讓後端不做網址格式驗證。
async function save() {
  state.value.error = null
  const body = {
    name: state.value.name,
    host_device_id: state.value.host_device_id as number,
    port: state.value.port,
    deploy_method: state.value.deploy_method,
    exposure: state.value.exposure,
    direct_public_url: state.value.exposure === 'direct_port' && state.value.direct_public_url.trim() ? state.value.direct_public_url.trim() : null,
    backup_method: state.value.backup_method,
    monitor_url: state.value.monitor_url.trim() || null,
    notes: state.value.notes,
  }
  let saved: Service
  try {
    saved = props.service
      ? await unwrap(api.PUT('/api/services/{service_id}', { params: { path: { service_id: props.service.id } }, body }))
      : await unwrap(api.POST('/api/services', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    state.value.error = { field: e.field, message: e.field === 'monitor_url' || e.field === 'direct_public_url' ? '網址需以 http:// 或 https:// 開頭' : e.message }
    return
  }
  show.value = false
  emit('saved', saved)
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="service ? '編輯服務' : '新增服務'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="名稱" :feedback="feedback('name')" :validation-status="feedback('name') ? 'error' : undefined">
          <NInput v-model:value="state.name" placeholder="例：Uptime Kuma" :input-props="{ name: 'service-name' }" />
        </NFormItem>
        <div class="two">
          <NFormItem label="執行主機">
            <NSelect v-model:value="state.host_device_id" :options="hostOptions" filterable data-testid="service-host" />
          </NFormItem>
          <NFormItem label="Port" :feedback="feedback('port')" :validation-status="feedback('port') ? 'error' : undefined">
            <NInputNumber v-model:value="state.port" :min="1" :max="65535" clearable class="full" :input-props="{ name: 'service-port' }" />
          </NFormItem>
        </div>
        <NFormItem label="部署方式">
          <NRadioGroup v-model:value="state.deploy_method">
            <NRadioButton v-for="o in toOptions(DEPLOY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem label="對外方式">
          <NRadioGroup v-model:value="state.exposure">
            <NRadioButton v-for="o in toOptions(EXPOSURE_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
          </NRadioGroup>
        </NFormItem>
        <NFormItem v-if="state.exposure === 'direct_port'" label="公開網址" :feedback="feedback('direct_public_url')" :validation-status="feedback('direct_public_url') ? 'error' : undefined">
          <NInput v-model:value="state.direct_public_url" placeholder="https://..." />
        </NFormItem>
        <p v-else-if="state.exposure === 'tunnel'" class="muted hint">公開網址會由 Cloudflare Tunnel 紀錄自動帶入。</p>
        <NFormItem label="監控網址（Uptime Kuma）" :feedback="feedback('monitor_url')" :validation-status="feedback('monitor_url') ? 'error' : undefined">
          <NInput v-model:value="state.monitor_url" placeholder="https://status.example.com/..." />
        </NFormItem>
        <NFormItem label="備份方式"><NInput v-model:value="state.backup_method" /></NFormItem>
        <NFormItem label="備註"><NInput v-model:value="state.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
      </NForm>
      <p v-if="state.error && !state.error.field" class="error" role="alert">{{ state.error.message }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.name.trim() || !state.host_device_id">儲存服務</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.dialog {
  width: min(560px, calc(100vw - 24px));
}

.two {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 12px;
}

.full {
  width: 100%;
}

.hint {
  margin: -8px 0 16px;
  font-size: 0.9rem;
}

.error {
  color: var(--danger);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
