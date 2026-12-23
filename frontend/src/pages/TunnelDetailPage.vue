<script setup lang="ts">
import { ChevronBackOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import AccessRouteDialog from '../components/AccessRouteDialog.vue'
import ImpactDialog from '../components/ImpactDialog.vue'
import SnapshotPanel from '../components/SnapshotPanel.vue'
import TunnelDialog from '../components/TunnelDialog.vue'
import { DEPLOY_LABELS, ROUTE_METHOD_LABELS, ROUTE_SCOPE_LABELS, TUNNEL_CONFIG_LABELS, formatDateTime } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const dialog = useDialog()
const message = useMessage()
const tunnel = ref<Schemas['TunnelOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const editing = ref(false)
const accessDialog = ref(false)
// 逐台 Connector 推演；整條通道沒有單一停機來源，不提供通道層級的入口
const impact = ref({ show: false, id: 0, name: '' })
const paths = ref<Record<number, Schemas['TracePath'][]>>({})

// 載入 Tunnel 與經過它的每條存取路徑的完整追蹤（網址 → 通道 → 站台與 Location → 服務 → 主機）。
async function load() {
  tunnel.value = await unwrap(api.GET('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.id } } }))
  const entries = await Promise.all(
    tunnel.value.routes.map(async (r) => [r.route_id, await unwrap(api.GET('/api/access-routes/{route_id}/path', { params: { path: { route_id: r.route_id } } }))] as const),
  )
  paths.value = Object.fromEntries(entries)
}

onMounted(async () => {
  await load()
  devices.value = await unwrap(api.GET('/api/devices'))
})

// 刪除 Tunnel：仍有存取網址使用時後端回 409 並列出網址，需先到網址管理解除；
// 解除後確認刪除，連同 Connector 與設定版本，存取網址與其他連線不受影響。
function remove() {
  dialog.warning({
    title: '刪除 Tunnel',
    content: `確定刪除「${tunnel.value?.name}」？將一併刪除 ${tunnel.value?.connectors.length ?? 0} 台 Connector 與所有設定版本。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 8000 })
        return
      }
      router.push('/tunnels')
    },
  })
}
</script>

<template>
  <!-- 回到清單的目的地固定，不依賴瀏覽紀錄；從服務、書籤或其他頁進入都回到同一份清單，載入中也可使用 -->
  <div class="stack">
    <RouterLink to="/tunnels" class="back">
      <NIcon :component="ChevronBackOutline" />
      回到清單
    </RouterLink>
    <NSkeleton v-if="!tunnel" text :repeat="6" />
    <template v-else>
      <div class="page-head">
        <div>
          <h1 class="page-title">{{ tunnel.name }}</h1>
          <div class="muted">Cloudflare Tunnel<template v-if="tunnel.modified_at">，設定修改於 {{ formatDateTime(tunnel.modified_at) }}</template></div>
        </div>
        <div class="actions">
          <NButton @click="editing = true">編輯</NButton>
          <NButton type="error" ghost @click="remove">刪除</NButton>
        </div>
      </div>

      <section class="panel">
        <dl class="facts">
          <div><dt>Tunnel ID</dt><dd class="mono">{{ tunnel.tunnel_uuid ?? '—' }}</dd></div>
          <div><dt>設定方式</dt><dd>{{ TUNNEL_CONFIG_LABELS[tunnel.config_method] }}</dd></div>
          <div><dt>建立日</dt><dd>{{ tunnel.created_on ?? '—' }}</dd></div>
        </dl>
        <p v-if="tunnel.notes" class="notes">{{ tunnel.notes }}</p>
      </section>

      <!-- 每台 cloudflared 部署一列；增減在「編輯」中與通道一起儲存，確保至少保留一台 -->
      <section class="panel" aria-labelledby="connectors-title">
        <div class="section-head">
          <h2 id="connectors-title" class="section-title">Connector</h2>
          <span class="muted small">{{ tunnel.connectors.length }} 台</span>
        </div>
        <ul class="connectors" data-testid="connector-list">
          <li v-for="c in tunnel.connectors" :key="c.id">
            <RouterLink :to="`/devices/${c.device.id}`" class="device">{{ c.device.name }}</RouterLink>
            <span class="muted small">{{ DEPLOY_LABELS[c.install_method] }}</span>
            <code v-if="c.config_path" class="mono">{{ c.config_path }}</code>
            <span v-if="c.notes" class="muted small">{{ c.notes }}</span>
            <span class="spacer" />
            <NButton size="tiny" quaternary :aria-label="`故障影響：${c.device.name} 的 Connector`" @click="impact = { show: true, id: c.id, name: `${c.device.name} 的 Connector` }">故障影響</NButton>
          </li>
        </ul>
      </section>

      <!-- 經過此通道的存取路徑（反查）；網址本身在「存取網址」管理，這裡可帶入此通道新增 -->
      <section class="panel" aria-labelledby="hosts-title">
        <div class="section-head">
          <h2 id="hosts-title" class="section-title">存取網址</h2>
          <NButton size="small" @click="accessDialog = true">新增存取網址</NButton>
        </div>
        <p v-if="tunnel.routes.length === 0" class="muted">尚無存取網址經過此通道。</p>
        <ul class="hosts" data-testid="hostname-list">
          <li v-for="r in tunnel.routes" :key="r.route_id">
            <div class="host-head">
              <a :href="r.url" target="_blank" rel="noopener" class="hostname">{{ r.url }}</a>
              <NTag size="small" :type="r.scope === 'external' ? 'info' : 'default'" :bordered="false">{{ ROUTE_SCOPE_LABELS[r.scope] }}</NTag>
              <span class="muted small">{{ ROUTE_METHOD_LABELS[r.method] }}</span>
              <NTag v-if="r.access_protected" size="small" type="success" :bordered="false">Access 保護</NTag>
              <span class="spacer" />
              <RouterLink :to="`/access/${r.endpoint_id}`" class="small">管理網址</RouterLink>
            </div>
            <ol v-for="p in paths[r.route_id] ?? []" :key="p.url" class="path" :aria-label="`${p.url} 的路徑`" data-testid="exposure-path">
              <li v-for="seg in p.segments" :key="`${seg.kind}-${seg.id}`">
                <RouterLink :to="seg.link">{{ seg.label }}</RouterLink>
              </li>
            </ol>
          </li>
        </ul>
      </section>

      <SnapshotPanel owner="tunnel" :owner-id="tunnel.id" @saved="load" />

      <ImpactDialog v-model:show="impact.show" kind="connector" :id="impact.id" :name="impact.name" />
      <TunnelDialog v-model:show="editing" :tunnel="tunnel" :devices="devices" @saved="load" />
      <AccessRouteDialog v-model:show="accessDialog" :preset="{ scope: 'external', method: 'tunnel', tunnel_id: tunnel.id }" @saved="load" />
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

.actions {
  display: flex;
  gap: 8px;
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

.mono {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
}

.notes {
  white-space: pre-wrap;
  margin: 16px 0 0;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.connectors {
  list-style: none;
  margin: 0;
  padding: 0;
}

.connectors > li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 10px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
  word-break: break-all;
}

.device {
  font-weight: 600;
}

.hosts {
  list-style: none;
  margin: 0;
  padding: 0;
}

.hosts > li {
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.host-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.hostname {
  font-weight: 600;
  word-break: break-all;
}

.spacer {
  flex: 1;
}

/* 對外路徑以箭頭串接，窄螢幕自動換行 */
.path {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin: 8px 0 0;
  padding: 0;
  font-size: var(--text-sm);
}

.path li:not(:last-child)::after {
  content: '→';
  margin-left: 4px;
  color: var(--ink-soft);
}
</style>
