<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NSelect, NSwitch } from 'naive-ui'
import { ref, watch } from 'vue'
import { ApiError, api, unwrap, type Schemas } from '../api/client'

type Hostname = Schemas['HostnameOut']

// 新增或編輯 Tunnel 公開網址；輸入內部位址時建議「經由」的 Nginx 站台，使用者確認後才套用。
const props = defineProps<{
  tunnelId: number
  hostname: Hostname | null
  services: Schemas['ServiceOut'][]
  sites: Schemas['NginxSiteOut'][]
}>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [] }>()

// 表單狀態用 ref 而非 reactive：此元件以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  hostname: '',
  service_id: null as number | null,
  nginx_site_id: null as number | null,
  internal_address: '',
  access_protected: false,
  notes: '',
  error: '',
})
const suggestions = ref<Schemas['SiteSuggestion'][]>([])

// 開啟時重設表單。
watch(show, (open) => {
  if (!open) return
  const h = props.hostname
  Object.assign(state.value, {
    hostname: h?.hostname ?? '',
    service_id: h?.service?.id ?? null,
    nginx_site_id: h?.nginx_site?.id ?? null,
    internal_address: h?.internal_address ?? '',
    access_protected: h?.access_protected ?? false,
    notes: h?.notes ?? '',
    error: '',
  })
  suggestions.value = []
})

let timer: number | undefined
// 內部位址輸入防抖後查詢可能經由的 Nginx 站台。
watch(
  () => state.value.internal_address,
  (address) => {
    window.clearTimeout(timer)
    if (!address.trim()) {
      suggestions.value = []
      return
    }
    timer = window.setTimeout(async () => {
      suggestions.value = await unwrap(api.GET('/api/nginx-suggestions', { params: { query: { address } } }))
    }, 300)
  },
)

// 採用建議：設定經由站台，若站台有 upstream 服務且尚未選服務，一併帶入。
function adopt(s: Schemas['SiteSuggestion']) {
  state.value.nginx_site_id = s.id
  const site = props.sites.find((x) => x.id === s.id)
  if (site?.upstream && !state.value.service_id) state.value.service_id = site.upstream.id
}

async function save() {
  const body = {
    hostname: state.value.hostname,
    service_id: state.value.service_id,
    nginx_site_id: state.value.nginx_site_id,
    internal_address: state.value.internal_address,
    access_protected: state.value.access_protected,
    notes: state.value.notes,
  }
  try {
    if (props.hostname) {
      await unwrap(api.PUT('/api/tunnel-hostnames/{hostname_id}', { params: { path: { hostname_id: props.hostname.id } }, body }))
    } else {
      await unwrap(api.POST('/api/tunnels/{tunnel_id}/hostnames', { params: { path: { tunnel_id: props.tunnelId } }, body }))
    }
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    state.value.error = e.field === 'hostname' && e.code === 'validation_error' ? '請只填網域，例如 home.example.com（不含 https:// 與路徑）' : e.message
    return
  }
  show.value = false
  emit('saved')
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="hostname ? '編輯公開網址' : '新增公開網址'" class="dialog">
    <form @submit.prevent="save">
      <NForm label-placement="top">
        <NFormItem label="公開網址（主機名稱）"><NInput v-model:value="state.hostname" placeholder="home.example.com" :input-props="{ name: 'hostname' }" /></NFormItem>
        <NFormItem label="內部位址"><NInput v-model:value="state.internal_address" placeholder="http://192.168.50.10:80" :input-props="{ name: 'internal-address' }" /></NFormItem>
        <div v-if="suggestions.length && !suggestions.some((s) => s.id === state.nginx_site_id)" class="suggest" data-testid="site-suggestion">
          <span>內部位址指向 Nginx 站台：</span>
          <NButton v-for="s in suggestions" :key="s.id" size="small" @click="adopt(s)">經由 {{ s.server_name }}:{{ s.listen_port }}</NButton>
        </div>
        <NFormItem label="經由 Nginx 站台">
          <NSelect v-model:value="state.nginx_site_id" :options="sites.map((s) => ({ label: `${s.server_name}:${s.listen_port}（${s.host.name}）`, value: s.id }))" clearable />
        </NFormItem>
        <NFormItem label="對應服務">
          <NSelect v-model:value="state.service_id" :options="services.map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id }))" filterable clearable data-testid="hostname-service" />
        </NFormItem>
        <NFormItem label="Cloudflare Access 保護"><NSwitch v-model:value="state.access_protected" /></NFormItem>
        <NFormItem label="備註"><NInput v-model:value="state.notes" /></NFormItem>
      </NForm>
      <p v-if="state.error" class="error" role="alert">{{ state.error }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.hostname.trim() || !state.internal_address.trim()">儲存公開網址</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.dialog {
  width: min(540px, calc(100vw - 24px));
}

.suggest {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: -8px 0 16px;
  padding: 8px 10px;
  background: #e7eef7;
  border-radius: 6px;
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
