<script setup lang="ts">
import { NButton, NDatePicker, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect } from 'naive-ui'
import { reactive, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { DEPLOY_LABELS, TUNNEL_CONFIG_LABELS, isoDateToTimestamp, timestampToIsoDate, toOptions } from '../utils/format'

type Tunnel = Schemas['TunnelOut']

// 新增或編輯 Tunnel；只記錄憑證「存放在哪裡」，不貼憑證本身。
const props = defineProps<{ tunnel: Tunnel | null; devices: Schemas['DeviceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Tunnel] }>()

const form = reactive({
  name: '',
  tunnel_uuid: '',
  config_method: 'config_yml' as 'dashboard' | 'config_yml',
  host_device_id: null as number | null,
  install_method: 'docker' as 'docker' | 'system',
  created_on: null as number | null,
  credentials_location: '',
  notes: '',
  error: '',
})

// 開啟時重設表單。
watch(show, (open) => {
  if (!open) return
  const t = props.tunnel
  Object.assign(form, {
    name: t?.name ?? '',
    tunnel_uuid: t?.tunnel_uuid ?? '',
    config_method: (t?.config_method as 'dashboard' | 'config_yml' | undefined) ?? 'config_yml',
    host_device_id: t?.host.id ?? null,
    install_method: (t?.install_method as 'docker' | 'system' | undefined) ?? 'docker',
    created_on: isoDateToTimestamp(t?.created_on),
    credentials_location: t?.credentials_location ?? '',
    notes: t?.notes ?? '',
    error: '',
  })
})

async function save() {
  const body = {
    name: form.name,
    tunnel_uuid: form.tunnel_uuid,
    config_method: form.config_method,
    host_device_id: form.host_device_id as number,
    install_method: form.install_method,
    created_on: timestampToIsoDate(form.created_on),
    credentials_location: form.credentials_location,
    notes: form.notes,
  }
  let saved: Tunnel
  try {
    saved = props.tunnel
      ? await unwrap(api.PUT('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.tunnel.id } }, body }))
      : await unwrap(api.POST('/api/tunnels', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    form.error = e.field === 'tunnel_uuid' && e.code === 'validation_error' ? 'Tunnel ID 必須是 UUID 格式' : e.message
    return
  }
  show.value = false
  emit('saved', saved)
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="tunnel ? '編輯 Tunnel' : '新增 Tunnel'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <div class="two">
          <NFormItem label="名稱"><NInput v-model:value="form.name" :input-props="{ name: 'tunnel-name' }" /></NFormItem>
          <NFormItem label="cloudflared 執行主機">
            <NSelect v-model:value="form.host_device_id" :options="devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id }))" filterable data-testid="tunnel-host" />
          </NFormItem>
        </div>
        <NFormItem label="Tunnel ID"><NInput v-model:value="form.tunnel_uuid" placeholder="可留空，UUID 格式" class="mono" /></NFormItem>
        <div class="two">
          <NFormItem label="設定方式">
            <NRadioGroup v-model:value="form.config_method">
              <NRadioButton v-for="o in toOptions(TUNNEL_CONFIG_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </NRadioGroup>
          </NFormItem>
          <NFormItem label="安裝方式">
            <NRadioGroup v-model:value="form.install_method">
              <NRadioButton v-for="o in toOptions(DEPLOY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </NRadioGroup>
          </NFormItem>
        </div>
        <div class="two">
          <NFormItem label="建立日"><NDatePicker v-model:value="form.created_on" type="date" clearable class="full" /></NFormItem>
          <NFormItem label="憑證存放位置"><NInput v-model:value="form.credentials_location" placeholder="例：1Password / cloudflared home" /></NFormItem>
        </div>
        <NFormItem label="備註"><NInput v-model:value="form.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
      </NForm>
      <p v-if="form.error" class="error" role="alert">{{ form.error }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!form.name.trim() || !form.host_device_id">儲存 Tunnel</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.dialog {
  width: min(600px, calc(100vw - 24px));
}

.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.full {
  width: 100%;
}

.mono :deep(input) {
  font-family: var(--font-mono);
}

.error {
  color: var(--danger);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

@media (max-width: 767px) {
  .two {
    grid-template-columns: 1fr;
  }
}
</style>
