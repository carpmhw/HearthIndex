<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NInputNumber, NModal, NSelect } from 'naive-ui'
import { reactive, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { SSL_LABELS, toOptions } from '../utils/format'

type Site = Schemas['NginxSiteOut']

// 新增或編輯 Nginx 站台；upstream 指向服務，讓服務頁能反查到反向代理。
const props = defineProps<{ site: Site | null; devices: Schemas['DeviceOut'][]; services: Schemas['ServiceOut'][] }>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [Site] }>()

const form = reactive({
  host_device_id: null as number | null,
  server_name: '',
  upstream_service_id: null as number | null,
  listen_port: 80,
  ssl_source: 'none' as Site['ssl_source'],
  config_path: '',
  notes: '',
  error: '',
})

// 開啟時重設表單。
watch(show, (open) => {
  if (!open) return
  const s = props.site
  Object.assign(form, {
    host_device_id: s?.host.id ?? null,
    server_name: s?.server_name ?? '',
    upstream_service_id: s?.upstream?.id ?? null,
    listen_port: s?.listen_port ?? 80,
    ssl_source: s?.ssl_source ?? 'none',
    config_path: s?.config_path ?? '',
    notes: s?.notes ?? '',
    error: '',
  })
})

async function save() {
  const body = {
    host_device_id: form.host_device_id as number,
    server_name: form.server_name,
    upstream_service_id: form.upstream_service_id,
    listen_port: form.listen_port,
    ssl_source: form.ssl_source,
    config_path: form.config_path,
    notes: form.notes,
  }
  let saved: Site
  try {
    saved = props.site
      ? await unwrap(api.PUT('/api/nginx-sites/{site_id}', { params: { path: { site_id: props.site.id } }, body }))
      : await unwrap(api.POST('/api/nginx-sites', { body }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    form.error = e.message
    return
  }
  show.value = false
  emit('saved', saved)
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="site ? '編輯 Nginx 站台' : '新增 Nginx 站台'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <div class="two">
          <NFormItem label="server_name"><NInput v-model:value="form.server_name" placeholder="home.example.com" :input-props="{ name: 'server-name' }" /></NFormItem>
          <NFormItem label="監聽 Port"><NInputNumber v-model:value="form.listen_port" :min="1" :max="65535" class="full" /></NFormItem>
        </div>
        <NFormItem label="執行主機">
          <NSelect v-model:value="form.host_device_id" :options="devices.map((d) => ({ label: `${d.name}（${d.type_name}）`, value: d.id }))" filterable data-testid="site-host" />
        </NFormItem>
        <NFormItem label="upstream 服務">
          <NSelect v-model:value="form.upstream_service_id" :options="services.map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id }))" filterable clearable data-testid="site-upstream" />
        </NFormItem>
        <div class="two">
          <NFormItem label="SSL 憑證來源"><NSelect v-model:value="form.ssl_source" :options="toOptions(SSL_LABELS)" /></NFormItem>
          <NFormItem label="設定檔路徑"><NInput v-model:value="form.config_path" placeholder="/etc/nginx/conf.d/home.conf" /></NFormItem>
        </div>
        <NFormItem label="備註"><NInput v-model:value="form.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
      </NForm>
      <p v-if="form.error" class="error" role="alert">{{ form.error }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!form.server_name.trim() || !form.host_device_id">儲存站台</NButton>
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
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.full {
  width: 100%;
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
