<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput, NModal, NRadio, NRadioButton, NRadioGroup, NSelect, NSwitch } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import { DNS_LABELS, PROXY_LABELS, ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS, portLabel, toOptions } from '../utils/format'

type Endpoint = Schemas['EndpointOut']
type Route = Schemas['RouteOut']
type Review = Schemas['ReviewOut']
type RouteBody = Schemas['RouteIn']

// 存取網址與路徑的共用表單，四種用途：
// - 新增網址（endpoint 與 route 皆為 null）：輸入網址並建立第一條路徑；網址已存在時可改加到既有網址
// - 在既有網址加路徑（只給 endpoint）、編輯路徑（給 endpoint 與 route）
// - 核對待確認紀錄（給 review）：以原值預填，確認後建立路徑並移除待確認紀錄
// preset 讓服務、Tunnel 頁帶入目前的服務或通道。切換方式時清掉不適用的關聯，避免送出矛盾的資料。
const props = defineProps<{
  endpoint?: Endpoint | null
  route?: Route | null
  review?: Review | null
  preset?: Partial<RouteBody>
}>()
const show = defineModel<boolean>('show', { required: true })
const emit = defineEmits<{ saved: [endpointId: number] }>()

const BLANK: RouteBody = {
  scope: 'external',
  method: 'direct',
  dns_provider: null,
  cf_proxy: null,
  access_protected: false,
  internal_address: null,
  service_id: null,
  service_port_id: null,
  nginx_site_id: null,
  tunnel_id: null,
  notes: null,
}

// 表單狀態用 ref 而非 reactive：此類對話框以 reactive 時 vue-tsc 會誤判範本中的屬性存取。
const state = ref({
  url: '',
  route: { ...BLANK },
  error: null as { field: string | null; message: string } | null,
  existing: null as { id: number; name: string } | null,
})
const services = ref<Schemas['ServiceOut'][]>([])
const sites = ref<Schemas['NginxSiteOut'][]>([])
const tunnels = ref<Schemas['TunnelOut'][]>([])
const suggestions = ref<Schemas['SiteSuggestion'][]>([])

// 待確認紀錄的原值轉成預填網址：Tunnel 公開網址補成 https 根網址，服務的直接網址照原值
function reviewUrl(review: Review): string {
  const original = review.original as Record<string, unknown>
  if (typeof original.hostname === 'string') return `https://${original.hostname}/`
  return typeof original.direct_public_url === 'string' ? original.direct_public_url : ''
}

// 開啟時依用途預填，並載入可選的服務、站台與通道
watch(show, async (open) => {
  if (!open) return
  const review = props.review
  const fromReview: Partial<RouteBody> = review
    ? {
        scope: 'external',
        method: review.tunnel ? (review.nginx_site ? 'tunnel_nginx' : 'tunnel') : 'direct',
        tunnel_id: review.tunnel?.id ?? null,
        nginx_site_id: review.nginx_site?.id ?? null,
        service_id: review.nginx_site ? null : (review.service?.id ?? null),
        internal_address: typeof review.original.internal_address === 'string' ? review.original.internal_address : null,
        access_protected: review.original.access_protected === true,
      }
    : {}
  const r = props.route
  state.value = {
    url: props.endpoint?.url ?? (review ? reviewUrl(review) : ''),
    route: r
      ? {
          scope: r.scope,
          method: r.method,
          dns_provider: r.dns_provider,
          cf_proxy: r.cf_proxy,
          access_protected: r.access_protected,
          internal_address: r.internal_address,
          service_id: r.service?.id ?? null,
          service_port_id: r.service_port?.id ?? null,
          nginx_site_id: r.nginx_site?.id ?? null,
          tunnel_id: r.tunnel?.id ?? null,
          notes: r.notes,
        }
      : { ...BLANK, ...fromReview, ...props.preset },
    error: null,
    existing: null,
  }
  suggestions.value = []
  const [s, n, t] = await Promise.all([unwrap(api.GET('/api/services')), unwrap(api.GET('/api/nginx-sites')), unwrap(api.GET('/api/tunnels'))])
  services.value = s
  sites.value = n
  tunnels.value = t
})

// 網址主機是 IP 時沒有 DNS 代管、Proxy 與 Access；既有網址以後端判斷為準，輸入中的網址在前端粗判
const isIp = computed(() => {
  if (props.endpoint) return props.endpoint.is_ip
  const host = /^https?:\/\/(\[[^\]]+\]|[^/:?#]+)/i.exec(state.value.url.trim())?.[1] ?? ''
  return host.startsWith('[') || /^\d+(\.\d+){3}$/.test(host)
})

const method = computed(() => state.value.route.method)
const usesTunnel = computed(() => method.value === 'tunnel' || method.value === 'tunnel_nginx')
const usesSite = computed(() => method.value === 'nginx' || method.value === 'tunnel_nginx')
const usesService = computed(() => method.value === 'direct' || method.value === 'tunnel')
const usesAddress = computed(() => method.value !== 'nginx')
const proxyApplies = computed(() => !isIp.value && state.value.route.dns_provider === 'cloudflare' && !usesTunnel.value)

// 切換方式、DNS 或網址類型時清除不再適用的欄位；後端遇到殘留會回 422，這裡先替使用者清乾淨
watch([method, isIp, () => state.value.route.dns_provider], () => {
  const r = state.value.route
  if (!usesSite.value) r.nginx_site_id = null
  if (!usesTunnel.value) r.tunnel_id = null
  if (!usesService.value) {
    r.service_id = null
    r.service_port_id = null
  }
  if (!usesAddress.value) r.internal_address = null
  if (!proxyApplies.value) r.cf_proxy = null
  if (isIp.value) {
    r.dns_provider = null
    r.access_protected = false
  }
})

let timer: number | undefined
// Tunnel + Nginx 輸入內部位址時，依站台主機 IP 與監聽 Port 列出可能經由的站台；採用才會改選站台
watch(
  () => [state.value.route.internal_address, method.value] as const,
  ([address, m]) => {
    window.clearTimeout(timer)
    if (m !== 'tunnel_nginx' || !address?.trim()) {
      suggestions.value = []
      return
    }
    timer = window.setTimeout(async () => {
      suggestions.value = await unwrap(api.GET('/api/nginx-suggestions', { params: { query: { address } } }))
    }, 300)
  },
)

// 改選服務時清除目標埠：舊埠屬於原服務，留著送出會被後端以 422 拒絕。
// 開啟對話框會整份替換 route，這時的變化是預填而非改選，以 route 物件是否相同區分
watch(
  () => [state.value.route, state.value.route.service_id] as const,
  ([route, id], [oldRoute, oldId]) => {
    if (route === oldRoute && id !== oldId) route.service_port_id = null
  },
)

// 所選服務的連接埠；這是服務本身的目標埠，與網址的 Port（例如外網 443）分開記錄
const portOptions = computed(() => (services.value.find((s) => s.id === state.value.route.service_id)?.ports ?? []).map((p) => ({ label: portLabel(p), value: p.id })))

const serviceOptions = computed(() => services.value.map((s) => ({ label: `${s.name}（${s.host.name}）`, value: s.id })))
const siteOptions = computed(() => sites.value.map((s) => ({ label: `${s.server_name}:${s.listen_port}（${s.host.name}）`, value: s.id })))
const tunnelOptions = computed(() => tunnels.value.map((t) => ({ label: t.name, value: t.id })))
const urlEditable = computed(() => !props.endpoint)
const title = computed(() => (props.review ? '核對待確認紀錄' : props.route ? '編輯存取路徑' : props.endpoint ? '新增存取路徑' : '新增存取網址'))

// 後端欄位可能帶前綴（routes.0.、route.）；表單只依欄位名稱標示
const errorField = computed(() => state.value.error?.field?.replace(/^(routes\.\d+\.|route\.)/, '') ?? null)
function feedback(field: string) {
  return errorField.value === field ? state.value.error!.message : undefined
}

// 表單上沒有對應位置的錯誤（或網址已存在以外的衝突）顯示在下方
const SHOWN_FIELDS = ['url', 'scope', 'method', 'dns_provider', 'cf_proxy', 'access_protected', 'internal_address', 'service_id', 'service_port_id', 'nginx_site_id', 'tunnel_id', 'notes']
const generalError = computed(() => (state.value.error && !state.value.existing && !SHOWN_FIELDS.includes(errorField.value ?? '') ? state.value.error.message : null))

// 送出；空白文字欄位送 null，讓後端統一判斷是否填寫
async function save(target?: { id: number }) {
  state.value.error = null
  const route: RouteBody = { ...state.value.route, internal_address: state.value.route.internal_address?.trim() || null, notes: state.value.route.notes?.trim() || null }
  const endpointId = target?.id ?? props.endpoint?.id
  try {
    let id: number
    if (props.route) {
      id = (await unwrap(api.PUT('/api/access-routes/{route_id}', { params: { path: { route_id: props.route.id } }, body: route }))).endpoint_id
    } else if (props.review) {
      id = (await unwrap(api.POST('/api/access-reviews/{review_id}/resolve', { params: { path: { review_id: props.review.id } }, body: { url: state.value.url, route } }))).id
    } else if (endpointId) {
      id = (await unwrap(api.POST('/api/access-endpoints/{endpoint_id}/routes', { params: { path: { endpoint_id: endpointId } }, body: route }))).endpoint_id
    } else {
      id = (await unwrap(api.POST('/api/access-endpoints', { body: { url: state.value.url, routes: [route] } }))).id
    }
    show.value = false
    emit('saved', id)
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    const existing = e.code === 'duplicate_endpoint' ? (e.conflicts[0] as { id: number; name: string } | undefined) : undefined
    state.value.existing = existing ?? null
    const message = e.code === 'validation_error' && e.field?.endsWith('url') ? '網址需為 http:// 或 https:// 開頭的網域或 IP，可加 Port 與路徑，不可含帳密、查詢字串或 #' : e.message
    state.value.error = { field: e.field, message }
  }
}
</script>

<template>
  <NModal v-model:show="show" preset="card" :title="title" class="dialog-md">
    <form @submit.prevent="save()">
      <NForm label-placement="top">
        <NFormItem label="網址" :feedback="feedback('url')" :validation-status="feedback('url') ? 'error' : undefined">
          <NInput v-model:value="state.url" :disabled="!urlEditable" placeholder="https://app.example.com 或 http://192.168.50.20:2283/" :input-props="{ name: 'access-url' }" />
        </NFormItem>
        <div v-if="state.existing" class="existing" role="status" data-testid="existing-endpoint">
          <span>已有相同的網址 {{ state.existing.name }}。</span>
          <RouterLink :to="`/access/${state.existing.id}`" @click="show = false">查看既有網址</RouterLink>
          <NButton size="small" @click="save(state.existing)">把這條路徑加到既有網址</NButton>
        </div>
        <p v-if="review" class="muted hint" data-testid="review-original">原始紀錄：{{ JSON.stringify(review.original) }}</p>

        <div class="two">
          <NFormItem label="網路">
            <NRadioGroup v-model:value="state.route.scope">
              <NRadioButton v-for="o in toOptions(ROUTE_SCOPE_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </NRadioGroup>
          </NFormItem>
          <NFormItem v-if="!isIp" label="DNS 代管" :feedback="feedback('dns_provider')" :validation-status="feedback('dns_provider') ? 'error' : undefined">
            <NSelect v-model:value="state.route.dns_provider" :options="toOptions(DNS_LABELS)" placeholder="不詳" clearable data-testid="route-dns" />
          </NFormItem>
        </div>
        <NFormItem label="連線方式" :feedback="feedback('method')" :validation-status="feedback('method') ? 'error' : undefined">
          <NRadioGroup v-model:value="state.route.method">
            <div class="choices">
              <NRadio v-for="o in toOptions(ROUTE_METHOD_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </div>
          </NRadioGroup>
        </NFormItem>
        <NFormItem v-if="proxyApplies" label="Cloudflare Proxy" :feedback="feedback('cf_proxy')" :validation-status="feedback('cf_proxy') ? 'error' : undefined">
          <NRadioGroup v-model:value="state.route.cf_proxy">
            <div class="choices">
              <NRadio v-for="o in toOptions(PROXY_LABELS)" :key="o.value" :value="o.value" :label="o.label" />
            </div>
          </NRadioGroup>
        </NFormItem>
        <NFormItem v-if="usesTunnel" label="Tunnel" :feedback="feedback('tunnel_id')" :validation-status="feedback('tunnel_id') ? 'error' : undefined">
          <NSelect v-model:value="state.route.tunnel_id" :options="tunnelOptions" filterable data-testid="route-tunnel" />
        </NFormItem>
        <NFormItem v-if="usesAddress" :label="usesTunnel ? '內部位址（cloudflared 轉送到）' : '內部位址（選填）'" :feedback="feedback('internal_address')" :validation-status="feedback('internal_address') ? 'error' : undefined">
          <NInput :value="state.route.internal_address ?? ''" placeholder="http://192.168.50.10:80" :input-props="{ name: 'route-internal-address' }" @update:value="(v: string) => (state.route.internal_address = v)" />
        </NFormItem>
        <div v-if="suggestions.length && !suggestions.some((s) => s.id === state.route.nginx_site_id)" class="suggest" data-testid="site-suggestion">
          <span>內部位址指向 Nginx 站台：</span>
          <NButton v-for="s in suggestions" :key="s.id" size="small" @click="state.route.nginx_site_id = s.id">經由 {{ s.server_name }}:{{ s.listen_port }}</NButton>
        </div>
        <NFormItem v-if="usesSite" label="Nginx 站台" :feedback="feedback('nginx_site_id')" :validation-status="feedback('nginx_site_id') ? 'error' : undefined">
          <NSelect v-model:value="state.route.nginx_site_id" :options="siteOptions" filterable data-testid="route-site" />
        </NFormItem>
        <p v-if="usesSite" class="muted hint">服務由站台的 Location 規則決定，不在這裡指定。</p>
        <NFormItem v-if="usesService" :label="method === 'tunnel' ? '服務（選填）' : '服務'" :feedback="feedback('service_id')" :validation-status="feedback('service_id') ? 'error' : undefined">
          <NSelect v-model:value="state.route.service_id" :options="serviceOptions" filterable clearable data-testid="route-service" />
        </NFormItem>
        <NFormItem v-if="usesService && state.route.service_id !== null" label="服務的目標連接埠（選填）" :feedback="feedback('service_port_id') ?? (portOptions.length ? '與網址的 Port 分開記錄，例如外網 443 經 Tunnel 到服務的 8080' : '此服務尚未登記連接埠')" :validation-status="feedback('service_port_id') ? 'error' : undefined">
          <NSelect v-model:value="state.route.service_port_id" :options="portOptions" :disabled="!portOptions.length" clearable data-control-label="目標連接埠" data-testid="route-service-port" />
        </NFormItem>
        <NFormItem v-if="!isIp" label="Cloudflare Access 保護" :feedback="feedback('access_protected')" :validation-status="feedback('access_protected') ? 'error' : undefined">
          <NSwitch v-model:value="state.route.access_protected" />
        </NFormItem>
        <NFormItem label="備註" :feedback="feedback('notes')" :validation-status="feedback('notes') ? 'error' : undefined">
          <NInput :value="state.route.notes ?? ''" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" @update:value="(v: string) => (state.route.notes = v)" />
        </NFormItem>
      </NForm>
      <p v-if="generalError" class="error" role="alert">{{ generalError }}</p>
      <div class="actions">
        <NButton @click="show = false">取消</NButton>
        <NButton type="primary" attr-type="submit" :disabled="!state.url.trim()">{{ review ? '確認並建立路徑' : '儲存' }}</NButton>
      </div>
    </form>
  </NModal>
</template>

<style scoped>
.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

/* 選項文字較長，用一般單選鈕讓窄螢幕自然換行 */
.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}

.hint {
  margin: -8px 0 16px;
  font-size: var(--text-sm);
  word-break: break-all;
}

.suggest,
.existing {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: -8px 0 16px;
  padding: 8px 10px;
  background: var(--accent-wash);
  border-radius: 6px;
  font-size: var(--text-sm);
  word-break: break-all;
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 767px) {
  .two {
    grid-template-columns: 1fr;
  }
}
</style>
