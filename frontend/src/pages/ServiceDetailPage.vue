<script setup lang="ts">
import { ChevronBackOutline, ChevronForwardOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NInput, NInputNumber, NRadio, NRadioGroup, NSelect, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AccessRouteDialog from '../components/AccessRouteDialog.vue'
import DependencyDialog from '../components/DependencyDialog.vue'
import ImpactDialog from '../components/ImpactDialog.vue'
import ServiceDialog from '../components/ServiceDialog.vue'
import { serviceListSession } from '../serviceListSession'
import { flowSentence } from '../utils/serviceFlow'
import { ACCESS_SCOPE_LABELS, APP_PROTOCOL_LABELS, DEPLOY_LABELS, NETWORK_MODE_LABELS, networkSyntax, DNS_LABELS, PROXY_LABELS, ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS, portLabel, portText } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const service = ref<Schemas['ServiceOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const editing = ref(false)
const impactOpen = ref(false)
// 服務已不存在（清單結果過期、別處已刪除）；只提供回清單重查，不自行跳到另一筆以免看錯對象
const missing = ref(false)

// 在最近清單結果中的位置；sessionStorage 是唯一來源，換服務時依新的 id 重新讀取
const position = computed(() => serviceListSession.neighbors(props.id))

const accessDialog = ref(false)
// 服務關聯對話框；target 為 null 表示新增
const dependencyDialog = ref({ show: false, target: null as Schemas['DependencyOut'] | null })

// 刪除一筆手填關聯；共用網路的唯讀項目沒有刪除按鈕
function removeDependency(relation: Schemas['DependencyOut']) {
  dialog.warning({
    title: '刪除服務關聯',
    content: `確定刪除「${relation.source.name} → ${relation.target.name}（${relation.kind.name}）」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/service-dependencies/{dependency_id}', { params: { path: { dependency_id: relation.id as number } } }))
      await load()
    },
  })
}
// 內網直接連線建議（主機有 IP 且服務有 HTTP／HTTPS 主機埠時才有）；略過只在本次檢視隱藏，不寫入任何資料
type Suggestion = Schemas['AccessSuggestion']
const suggestions = ref<Suggestion[]>([])
const skipped = ref(false)
// choice 是選中的建議網址（IP × 服務埠各一個）；協定、Port 與路徑可在確認前調整
const draft = ref({ choice: '', ip: '', scheme: 'http', port: null as number | null, path: '/', error: null as string | null })

// 選擇一個建議時以它的 IP、應用協定與主機埠重設草稿，路徑回到根目錄
function pick(s: Suggestion) {
  draft.value = { choice: s.url, ip: new URL(s.url).hostname, scheme: s.service_port.app_protocol, port: s.service_port.host_port, path: '/', error: null }
}

const chosen = computed(() => suggestions.value.find((s) => s.url === draft.value.choice) ?? null)

// 依使用者調整的協定、Port 與路徑組出完整網址；預設 Port 省略，與後端正規化一致
const preview = computed(() => {
  const d = draft.value
  const port = d.port && d.port !== (d.scheme === 'https' ? 443 : 80) ? `:${d.port}` : ''
  const path = d.path.trim().startsWith('/') ? d.path.trim() : `/${d.path.trim()}`
  return `${d.scheme}://${d.ip}${port}${path}`
})

// 載入目前 id 的服務與內網建議。逐筆切換時舊請求可能較晚回來，回應時 id 已改變就丟棄；
// 只處理 404（顯示已不存在），其他錯誤照常往外拋。
async function load() {
  const id = props.id
  try {
    const [result, suggested] = await Promise.all([
      unwrap(api.GET('/api/services/{service_id}', { params: { path: { service_id: id } } })),
      unwrap(api.GET('/api/services/{service_id}/access-suggestions', { params: { path: { service_id: id } } })),
    ])
    if (id !== props.id) return
    service.value = result
    suggestions.value = suggested
    if (suggested.length && !suggested.some((s) => s.url === draft.value.choice)) pick(suggested[0])
  } catch (e) {
    if (id !== props.id) return
    if (!(e instanceof ApiError) || e.status !== 404) throw e
    serviceListSession.removeFromSequence(id)
    missing.value = true
  }
}

onMounted(async () => {
  await load()
  devices.value = await unwrap(api.GET('/api/devices'))
})

// 上一筆／下一筆只換路由參數，元件會沿用，需自行重載；先清空舊內容避免標題短暫顯示上一筆
watch(
  () => props.id,
  () => {
    service.value = null
    missing.value = false
    editing.value = false
    skipped.value = false
    draft.value.choice = ''
    load()
  },
)

// 確認內網建議：只建立使用者確認的這一個網址（已有同網址的外網紀錄時沿用並新增內網路徑）
async function confirmSuggestion() {
  draft.value.error = null
  try {
    await unwrap(
      api.POST('/api/services/{service_id}/internal-access', {
        params: { path: { service_id: props.id } },
        body: { url: preview.value, service_port_id: chosen.value?.service_port.id ?? null },
      }),
    )
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    draft.value.error = e.message
    return
  }
  message.success(`已建立 ${preview.value}`)
  // 建立後回到剩餘建議的第一個與預設值，不沿用剛才調整過的協定與路徑
  draft.value.choice = ''
  await load()
}

// 刪除服務；仍被 Nginx 規則、存取網址或待確認紀錄參照時顯示後端列出的參照者。
function remove() {
  dialog.warning({
    title: '刪除服務',
    content: `確定刪除「${service.value?.name}」？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/services/{service_id}', { params: { path: { service_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      serviceListSession.removeFromSequence(props.id)
      router.push('/services')
    },
  })
}
</script>

<template>
  <div class="stack">
    <!-- 導覽列在切換期間保留，按鈕不會隨載入消失，鍵盤焦點留在原處可連續操作 -->
    <nav v-if="!missing" class="sequence-nav" aria-label="服務清單導覽" data-testid="sequence-nav">
      <RouterLink to="/services" class="back">
        <NIcon :component="ChevronBackOutline" />
        回到清單
      </RouterLink>
      <template v-if="position">
        <span class="muted" data-testid="sequence-position">第 {{ position.index }}／{{ position.total }} 筆</span>
        <div class="steps">
          <NButton size="small" :disabled="position.prev === null" @click="router.push(`/services/${position.prev}`)">
            <template #icon><NIcon :component="ChevronBackOutline" /></template>
            上一筆
          </NButton>
          <NButton size="small" icon-placement="right" :disabled="position.next === null" @click="router.push(`/services/${position.next}`)">
            <template #icon><NIcon :component="ChevronForwardOutline" /></template>
            下一筆
          </NButton>
        </div>
      </template>
    </nav>

    <div v-if="missing" class="panel missing" role="alert" data-testid="service-missing">
      <span>這筆服務已不存在，可能已在其他地方刪除。</span>
      <RouterLink to="/services">回到清單重新查詢</RouterLink>
    </div>
    <NSkeleton v-else-if="!service" text :repeat="6" />
    <template v-else>
      <div class="page-head">
        <div>
          <h1 class="page-title">{{ service.name }}</h1>
          <div class="muted sub">
            <NTag size="small" :bordered="false">{{ DEPLOY_LABELS[service.deploy_method] }}</NTag>
            <NTag size="small" :type="service.access.scope === 'none' ? 'default' : 'info'" :bordered="false" data-testid="service-scope">{{ ACCESS_SCOPE_LABELS[service.access.scope] }}</NTag>
          </div>
        </div>
        <div class="actions">
          <NButton @click="editing = true">編輯</NButton>
          <NButton @click="impactOpen = true">故障影響</NButton>
          <NButton type="error" ghost @click="remove">刪除</NButton>
        </div>
      </div>


      <section class="panel">
        <dl class="facts">
          <div><dt>執行主機</dt><dd><RouterLink :to="`/devices/${service.host.id}`">{{ service.host.name }}</RouterLink></dd></div>
          <div v-if="service.deploy_method === 'docker'" data-testid="service-network">
            <dt>網路模式</dt>
            <dd>
              <template v-if="service.network_mode">
                {{ NETWORK_MODE_LABELS[service.network_mode] }}
                <code class="syntax">{{ networkSyntax(service.network_mode, service.network_name, service.network_target?.name ?? null) }}</code>
                <template v-if="service.network_target">
                  ・<RouterLink :to="`/services/${service.network_target.id}`">{{ service.network_target.name }}</RouterLink>（{{ service.network_target.host.name }}）
                </template>
              </template>
              <template v-else>未指定</template>
            </dd>
          </div>
          <div><dt>備份方式</dt><dd>{{ service.backup_method ?? '—' }}</dd></div>
          <div>
            <dt>監控網址</dt>
            <dd><a v-if="service.monitor_url" :href="service.monitor_url" target="_blank" rel="noopener">{{ service.monitor_url }}</a><template v-else>未設定</template></dd>
          </div>
        </dl>
        <p v-if="service.notes" class="notes">{{ service.notes }}</p>
      </section>

      <section class="panel" aria-labelledby="ports-title">
        <h2 id="ports-title" class="section-title">連接埠</h2>
        <p v-if="!service.ports.length" class="muted">尚未登記連接埠。<template v-if="service.deploy_method === 'docker'">Docker 服務可同時記錄主機與容器 Port。</template></p>
        <ul v-else class="plain ports" data-testid="service-ports">
          <li v-for="p in service.ports" :key="p.id">
            <strong>{{ p.purpose ?? '未命名' }}</strong>
            <span>{{ portText(p) }}</span>
            <NTag size="small" :bordered="false">{{ APP_PROTOCOL_LABELS[p.app_protocol] }}</NTag>
            <span v-if="p.notes" class="muted small">{{ p.notes }}</span>
          </li>
        </ul>
        <p v-if="service.publisher" class="muted small" data-testid="service-publisher">
          共用網路：主機 Port 由 <RouterLink :to="`/services/${service.publisher.id}`">{{ service.publisher.name }}</RouterLink> 發布，映射登記在本服務。
        </p>
        <template v-if="service.network_users.length">
          <h3 class="sub-title">共用本服務網路的服務</h3>
          <p class="small" data-testid="network-users">
            <template v-for="(u, i) in service.network_users" :key="u.id"><template v-if="i">、</template><RouterLink :to="`/services/${u.id}`">{{ u.name }}</RouterLink></template>
          </p>
          <p class="muted small">共用的是網路命名空間，不代表流量經 VPN 或代理轉送。</p>
        </template>
        <template v-if="service.published_ports.length">
          <h3 class="sub-title">經本服務發布的映射</h3>
          <ul class="plain ports" data-testid="published-ports">
            <li v-for="p in service.published_ports" :key="p.port.id">
              <RouterLink :to="`/services/${p.service.id}`">{{ p.service.name }}</RouterLink>
              <span>{{ portLabel(p.port) }}</span>
              <NTag size="small" :bordered="false">{{ APP_PROTOCOL_LABELS[p.port.app_protocol] }}</NTag>
            </li>
          </ul>
        </template>
        <p v-if="service.ports.length && !service.ports.some((p) => p.host_port !== null && (p.app_protocol === 'http' || p.app_protocol === 'https'))" class="muted small">
          沒有應用協定為 HTTP／HTTPS 的主機 Port，因此不提供內網網址建議；可編輯連接埠補上協定，或直接新增存取網址。
        </p>
      </section>

      <section class="panel" aria-labelledby="urls-title">
        <div class="section-head">
          <h2 id="urls-title" class="section-title">存取網址</h2>
          <NButton size="small" @click="accessDialog = true">新增存取網址</NButton>
        </div>
        <p class="muted small summary" data-testid="access-summary">
          {{ ACCESS_SCOPE_LABELS[service.access.scope] }}<template v-if="service.access.methods.length">・{{ service.access.methods.map((m) => ROUTE_METHOD_LABELS[m]).join('、') }}</template>
        </p>
        <p v-if="service.pending_reviews" class="pending small" data-testid="pending-reviews">
          另有 {{ service.pending_reviews }} 筆升級時無法判斷的舊入口待確認，不計入上方摘要。<RouterLink to="/access">前往核對</RouterLink>
        </p>
        <ul class="plain" data-testid="service-urls">
          <li v-for="e in service.access.entries" :key="`${e.route_id}-${e.url}`">
            <a :href="e.url" target="_blank" rel="noopener" class="entry-url">{{ e.url }}</a>
            <NTag size="small" :type="e.scope === 'external' ? 'info' : 'default'" :bordered="false">{{ ROUTE_SCOPE_LABELS[e.scope] }}</NTag>
            <span class="muted">
              {{ ROUTE_METHOD_LABELS[e.method] }}
              <template v-if="e.tunnel">・Tunnel <RouterLink :to="`/tunnels/${e.tunnel.id}`">{{ e.tunnel.name }}</RouterLink></template>
              <template v-if="e.nginx_site">・<RouterLink :to="`/nginx-sites/${e.nginx_site.id}`">{{ e.nginx_site.name }}</RouterLink><template v-if="e.location_path"> 規則 <code class="location-path">{{ e.location_path }}</code></template></template>
              <template v-if="e.service_port">・目標 {{ portLabel(e.service_port) }}</template>
              <template v-if="e.dns_provider === 'cloudflare' && e.cf_proxy">・{{ PROXY_LABELS[e.cf_proxy] }}</template>
              <template v-else-if="e.dns_provider && e.dns_provider !== 'unknown'">・DNS {{ DNS_LABELS[e.dns_provider] }}</template>
            </span>
            <NTag v-if="e.access_protected" size="small" type="success" :bordered="false">Access 保護</NTag>
            <RouterLink :to="`/access/${e.endpoint_id}`" class="small">管理</RouterLink>
          </li>
        </ul>

        <div v-if="suggestions.length && !skipped" class="suggest" data-testid="internal-suggestion">
          <h3 class="suggest-title">內網網址建議</h3>
          <p class="muted small">依主機已配置的 IP 與 HTTP／HTTPS 主機 Port 建議內網直接連線，確認後才會建立。</p>
          <NRadioGroup :value="draft.choice" aria-label="選擇 IP 與連接埠" @update:value="(url: string) => pick(suggestions.find((s) => s.url === url)!)">
            <div class="choices">
              <NRadio v-for="s in suggestions" :key="s.url" :value="s.url" :label="`${s.ip}・${portLabel(s.service_port)}`" />
            </div>
          </NRadioGroup>
          <div class="draft">
            <NSelect v-model:value="draft.scheme" :options="[{ label: 'http', value: 'http' }, { label: 'https', value: 'https' }]" data-control-label="協定" class="scheme" />
            <NInputNumber v-model:value="draft.port" :min="1" :max="65535" :input-props="{ 'aria-label': 'Port' }" class="port" />
            <NInput v-model:value="draft.path" :input-props="{ 'aria-label': '路徑' }" class="path-input" />
          </div>
          <p class="small">預覽：<code data-testid="suggestion-preview">{{ preview }}</code></p>
          <p v-if="draft.error" class="error" role="alert">{{ draft.error }}</p>
          <div class="suggest-actions">
            <NButton size="small" @click="skipped = true">略過</NButton>
            <NButton size="small" type="primary" @click="confirmSuggestion">確認建立</NButton>
          </div>
        </div>
      </section>

      <section class="panel" aria-labelledby="dependency-title">
        <div class="section-head">
          <h2 id="dependency-title" class="section-title">服務關聯</h2>
          <NButton size="small" @click="dependencyDialog = { show: true, target: null }">新增關聯</NButton>
        </div>
        <div v-for="side in (['uses', 'used_by'] as const)" :key="side" class="relations" :data-testid="`dependencies-${side}`">
          <h3 class="sub-title">{{ side === 'uses' ? '使用的服務' : '使用此服務的服務' }}</h3>
          <p v-if="!service[side].length" class="muted small">尚無相關紀錄。</p>
          <ul v-else class="plain">
            <li v-for="r in service[side]" :key="r.id ?? `network-${r.source.id}-${r.target.id}`" data-testid="dependency">
              <NTag size="small" :bordered="false">{{ r.kind.name }}</NTag>
              <template v-for="other in [side === 'uses' ? r.target : r.source]" :key="other.id">
                <RouterLink :to="`/services/${other.id}`">{{ other.name }}</RouterLink>
                <span class="muted">（{{ other.host.name }}）</span>
              </template>
              <span v-if="r.target_port">{{ portLabel(r.target_port) }}</span>
              <code v-if="r.path" class="location-path">{{ r.path }}</code>
              <span v-if="r.notes" class="muted small">{{ r.notes }}</span>
              <span class="flow small" data-testid="dependency-flow">資料 {{ flowSentence(r.effective_flow, r.source.name, r.target.name) }}<span class="muted">・{{ r.flow_override ? '個別指定' : '跟隨類型' }}</span></span>
              <template v-if="r.readonly">
                <span class="muted small">由 Docker 網路模式帶入</span>
                <NButton v-if="side === 'uses'" size="tiny" quaternary @click="editing = true">修改網路模式</NButton>
                <RouterLink v-else :to="`/services/${r.source.id}`" class="small">到 {{ r.source.name }} 修改</RouterLink>
              </template>
              <span v-else class="relation-actions">
                <NButton size="tiny" quaternary :aria-label="`編輯關聯 ${r.source.name} → ${r.target.name}`" @click="dependencyDialog = { show: true, target: r }">編輯</NButton>
                <NButton size="tiny" quaternary type="error" :aria-label="`刪除關聯 ${r.source.name} → ${r.target.name}`" @click="removeDependency(r)">刪除</NButton>
              </span>
            </li>
          </ul>
        </div>
      </section>

      <section class="panel" aria-labelledby="proxy-title">
        <h2 id="proxy-title" class="section-title">反向代理</h2>
        <p v-if="!service.reverse_proxies.length" class="muted">尚無相關紀錄。</p>
        <ul class="plain">
          <li v-for="p in service.reverse_proxies" :key="p.location_id">
            <RouterLink :to="`/nginx-sites/${p.id}`">{{ p.server_name }}:{{ p.listen_port }}</RouterLink>
            <code class="location-path">{{ p.path }}</code>
            <span class="muted">於 {{ p.host_name }}</span>
          </li>
        </ul>
      </section>

      <ImpactDialog v-model:show="impactOpen" kind="service" :id="service.id" :name="service.name" />
      <ServiceDialog v-model:show="editing" :service="service" :devices="devices" @saved="load" />
      <DependencyDialog v-model:show="dependencyDialog.show" :service="service" :relation="dependencyDialog.target" @saved="load" />
      <AccessRouteDialog v-model:show="accessDialog" :preset="{ method: 'direct', service_id: service.id }" @saved="load" />
    </template>
  </div>
</template>

<style scoped>
.sequence-nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
}

.back {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.steps {
  display: flex;
  gap: 6px;
  margin-left: auto;
}

.missing {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.sub,
.actions {
  display: flex;
  gap: 8px;
  margin-top: 4px;
}

.facts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 12px 24px;
  margin: 0;
}

.facts dt {
  font-size: var(--text-aux);
  color: var(--ink-soft);
}

.facts dd {
  margin: 0;
  word-break: break-all;
}

.notes {
  white-space: pre-wrap;
  margin: 16px 0 0;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

.summary {
  margin: 0 0 4px;
}

.small {
  font-size: var(--text-sm);
}

.entry-url {
  word-break: break-all;
}

.pending {
  margin: 4px 0;
  color: var(--amber-ink);
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 2px 8px;
}

/* 內網建議：選 IP、調整協定／Port／路徑並預覽完整網址，確認才建立 */
.suggest {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--accent-wash);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.suggest-title {
  margin: 0;
  font-size: var(--text-base, 15px);
}

.suggest p {
  margin: 0;
  word-break: break-all;
}

.choices {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}

.draft {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.scheme {
  width: 100px;
}

.port {
  width: 130px;
}

.path-input {
  flex: 1 1 140px;
}

.suggest-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

/* Location 路徑以等寬字呈現，保留大小寫與尾斜線的原樣 */
.location-path {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
  word-break: break-all;
}

.syntax {
  font-size: var(--text-aux);
  overflow-wrap: anywhere;
}

.relation-actions {
  display: inline-flex;
  gap: 2px;
}

/* 資料流向與依賴關係分開標示：流向一律以原依賴的來源與目標描述，兩端看到的相同 */
.flow {
  overflow-wrap: anywhere;
}

.sub-title {
  font-size: var(--text-body);
  margin: 12px 0 4px;
}

.plain {
  list-style: none;
  margin: 0;
  padding: 0;
}

.plain li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  padding: 8px 0;
}
</style>
