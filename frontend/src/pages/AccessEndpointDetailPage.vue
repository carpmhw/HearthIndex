<script setup lang="ts">
import { ChevronBackOutline, CopyOutline, OpenOutline } from '@vicons/ionicons5'
import { NButton, NForm, NFormItem, NIcon, NInput, NModal, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AccessRouteDialog from '../components/AccessRouteDialog.vue'
import { copyText } from '../utils/clipboard'
import { DNS_LABELS, PROXY_LABELS, ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS } from '../utils/format'

type Route = Schemas['RouteOut']

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const confirm = useDialog()
const endpoint = ref<Schemas['EndpointOut'] | null>(null)
const missing = ref(false)
const paths = ref<Record<number, Schemas['TracePath'][]>>({})
const routeDialog = ref({ show: false, route: null as Route | null })
const edit = ref({ show: false, url: '', notes: '', error: null as string | null, existing: null as { id: number; name: string } | null })

// 載入網址與每條路徑的完整追蹤；網址不存在時改顯示提示與回清單
async function load() {
  const id = props.id
  try {
    const found = await unwrap(api.GET('/api/access-endpoints/{endpoint_id}', { params: { path: { endpoint_id: id } } }))
    const traced = await Promise.all(
      found.routes.map(async (r) => [r.id, await unwrap(api.GET('/api/access-routes/{route_id}/path', { params: { path: { route_id: r.id } } }))] as const),
    )
    if (id !== props.id) return
    endpoint.value = found
    paths.value = Object.fromEntries(traced)
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 404) throw e
    missing.value = true
  }
}

watch(
  () => props.id,
  () => {
    endpoint.value = null
    missing.value = false
    load()
  },
  { immediate: true },
)

// 複製完整網址；非安全來源下改用後備做法，仍失敗才請使用者手動複製
async function copy(url: string) {
  if (await copyText(url)) message.success('已複製網址')
  else message.warning('無法自動複製，請手動選取網址')
}

// 以目前的網址與備註開啟編輯對話框
function openEdit() {
  edit.value = { show: true, url: endpoint.value!.url, notes: endpoint.value!.notes ?? '', error: null, existing: null }
}

// 修改網址本身；改成 IP 時後端會清除各路徑不適用的 DNS、Proxy 與 Access。等價網址已存在時提供既有紀錄入口
async function saveEdit() {
  edit.value.error = null
  edit.value.existing = null
  try {
    await unwrap(api.PUT('/api/access-endpoints/{endpoint_id}', { params: { path: { endpoint_id: props.id } }, body: { url: edit.value.url, notes: edit.value.notes } }))
  } catch (e) {
    if (!(e instanceof ApiError)) throw e
    edit.value.existing = e.code === 'duplicate_endpoint' ? ((e.conflicts[0] as { id: number; name: string } | undefined) ?? null) : null
    edit.value.error = e.code === 'validation_error' ? '網址需為 http:// 或 https:// 開頭的網域或 IP，可加 Port 與路徑，不可含帳密、查詢字串或 #' : e.message
    return
  }
  edit.value.show = false
  await load()
}

// 刪除網址前顯示會一併刪除的路徑數量；服務、站台與通道不受影響
function removeEndpoint() {
  const count = endpoint.value?.routes.length ?? 0
  confirm.warning({
    title: '刪除存取網址',
    content: `確定刪除 ${endpoint.value?.url}？將一併刪除 ${count} 條路徑，服務、站台與 Tunnel 不受影響。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/access-endpoints/{endpoint_id}', { params: { path: { endpoint_id: props.id } } }))
      router.push('/access')
    },
  })
}

// 刪除單一路徑；網址與其他路徑保留
function removeRoute(route: Route) {
  confirm.warning({
    title: '刪除存取路徑',
    content: `確定刪除${ROUTE_SCOPE_LABELS[route.scope]}的「${ROUTE_METHOD_LABELS[route.method]}」路徑？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/access-routes/{route_id}', { params: { path: { route_id: route.id } } }))
      await load()
    },
  })
}
</script>

<template>
  <div class="stack">
    <RouterLink to="/access" class="back">
      <NIcon :component="ChevronBackOutline" />
      回到清單
    </RouterLink>
    <div v-if="missing" class="panel state" role="alert" data-testid="endpoint-missing">
      <span>這個存取網址已不存在。</span>
      <RouterLink to="/access">回到清單重新查詢</RouterLink>
    </div>
    <NSkeleton v-else-if="!endpoint" text :repeat="6" />
    <template v-else>
      <div class="page-head">
        <div class="title-block">
          <h1 class="page-title url">{{ endpoint.url }}</h1>
          <div class="muted">存取網址<template v-if="endpoint.is_ip">（IP）</template></div>
        </div>
        <div class="actions">
          <NButton @click="copy(endpoint.url)"><template #icon><NIcon :component="CopyOutline" /></template>複製</NButton>
          <NButton tag="a" :href="endpoint.url" target="_blank" rel="noopener"><template #icon><NIcon :component="OpenOutline" /></template>開啟</NButton>
          <NButton @click="openEdit">編輯網址</NButton>
          <NButton type="error" ghost @click="removeEndpoint">刪除</NButton>
        </div>
      </div>
      <p v-if="endpoint.notes" class="panel notes">{{ endpoint.notes }}</p>

      <section class="panel" aria-labelledby="routes-title">
        <div class="section-head">
          <h2 id="routes-title" class="section-title">路徑</h2>
          <NButton size="small" @click="routeDialog = { show: true, route: null }">新增路徑</NButton>
        </div>
        <p v-if="endpoint.routes.length === 0" class="muted">尚無路徑。新增內網或外網的連線方式後，服務會依路徑推導存取範圍。</p>
        <ul class="routes" data-testid="route-list">
          <li v-for="r in endpoint.routes" :key="r.id">
            <div class="route-head">
              <NTag size="small" :type="r.scope === 'external' ? 'info' : 'default'" :bordered="false">{{ ROUTE_SCOPE_LABELS[r.scope] }}</NTag>
              <strong>{{ ROUTE_METHOD_LABELS[r.method] }}</strong>
              <span v-if="r.dns_provider" class="muted small">DNS {{ DNS_LABELS[r.dns_provider] }}<template v-if="r.cf_proxy">・{{ PROXY_LABELS[r.cf_proxy] }}</template></span>
              <NTag v-if="r.access_protected" size="small" type="success" :bordered="false">Access 保護</NTag>
              <span class="spacer" />
              <NButton size="tiny" quaternary :aria-label="`編輯${ROUTE_SCOPE_LABELS[r.scope]}${ROUTE_METHOD_LABELS[r.method]}路徑`" @click="routeDialog = { show: true, route: r }">編輯</NButton>
              <NButton size="tiny" quaternary type="error" :aria-label="`刪除${ROUTE_SCOPE_LABELS[r.scope]}${ROUTE_METHOD_LABELS[r.method]}路徑`" @click="removeRoute(r)">刪除</NButton>
            </div>
            <p v-if="r.internal_address" class="muted small">內部位址 {{ r.internal_address }}</p>
            <ol v-for="p in paths[r.id] ?? []" :key="p.url" class="path" :aria-label="`${p.url} 的路徑`" data-testid="route-path">
              <li v-for="seg in p.segments" :key="`${seg.kind}-${seg.id}`"><RouterLink :to="seg.link">{{ seg.label }}</RouterLink></li>
              <li v-if="!p.segments.some((s) => s.kind === 'service')" class="muted">未關聯服務</li>
            </ol>
            <p v-if="r.notes" class="notes small">{{ r.notes }}</p>
          </li>
        </ul>
      </section>

      <AccessRouteDialog v-model:show="routeDialog.show" :endpoint="endpoint" :route="routeDialog.route" @saved="load" />
      <NModal v-model:show="edit.show" preset="card" title="編輯存取網址" class="dialog-sm">
        <form @submit.prevent="saveEdit">
          <NForm label-placement="top">
            <NFormItem label="網址" :feedback="edit.error ?? undefined" :validation-status="edit.error ? 'error' : undefined">
              <NInput v-model:value="edit.url" :input-props="{ name: 'endpoint-url' }" />
            </NFormItem>
            <p v-if="edit.existing" class="small"><RouterLink :to="`/access/${edit.existing.id}`" @click="edit.show = false">查看既有網址 {{ edit.existing.name }}</RouterLink></p>
            <NFormItem label="備註"><NInput v-model:value="edit.notes" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" /></NFormItem>
          </NForm>
          <div class="dialog-actions">
            <NButton @click="edit.show = false">取消</NButton>
            <NButton type="primary" attr-type="submit" :disabled="!edit.url.trim()">儲存網址</NButton>
          </div>
        </form>
      </NModal>
    </template>
  </div>
</template>

<style scoped>
.back {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  align-self: flex-start;
}

.title-block {
  min-width: 0;
}

.url {
  word-break: break-all;
}

.actions,
.dialog-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.dialog-actions {
  justify-content: flex-end;
}

.state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.notes {
  white-space: pre-wrap;
  margin: 0;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

.routes {
  list-style: none;
  margin: 0;
  padding: 0;
}

.routes > li {
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.route-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.spacer {
  flex: 1;
}

.small {
  font-size: var(--text-sm);
  margin: 4px 0 0;
}

/* 追蹤路徑以箭頭串接，窄螢幕自動換行 */
.path {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 2px 6px;
  margin: 6px 0 0;
  padding: 0;
  font-size: var(--text-sm);
  word-break: break-all;
}

.path li + li::before {
  content: '→';
  margin-right: 6px;
  color: var(--ink-soft);
}
</style>
