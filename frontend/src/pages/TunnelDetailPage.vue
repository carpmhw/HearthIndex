<script setup lang="ts">
import { ChevronBackOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NSkeleton, NTag, useDialog } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import HostnameDialog from '../components/HostnameDialog.vue'
import SnapshotPanel from '../components/SnapshotPanel.vue'
import TunnelDialog from '../components/TunnelDialog.vue'
import { DEPLOY_LABELS, TUNNEL_CONFIG_LABELS, formatDateTime } from '../utils/format'

type Hostname = Schemas['HostnameOut']

const props = defineProps<{ id: number }>()
const router = useRouter()
const dialog = useDialog()
const tunnel = ref<Schemas['TunnelOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const services = ref<Schemas['ServiceOut'][]>([])
const sites = ref<Schemas['NginxSiteOut'][]>([])
const editing = ref(false)
const hostnameDialog = ref({ show: false, target: null as Hostname | null })
const paths = ref<Record<number, Schemas['PathSegment'][]>>({})

// 載入 Tunnel 與每個公開網址的完整對外路徑。
async function load() {
  tunnel.value = await unwrap(api.GET('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.id } } }))
  const entries = await Promise.all(
    tunnel.value.hostnames.map(async (h) => [h.id, await unwrap(api.GET('/api/tunnel-hostnames/{hostname_id}/path', { params: { path: { hostname_id: h.id } } }))] as const),
  )
  paths.value = Object.fromEntries(entries)
}

onMounted(async () => {
  await load()
  const [d, s, n] = await Promise.all([unwrap(api.GET('/api/devices')), unwrap(api.GET('/api/services')), unwrap(api.GET('/api/nginx-sites'))])
  devices.value = d
  services.value = s
  sites.value = n
})

// 刪除前顯示將一併刪除的公開網址數量。
function remove() {
  const count = tunnel.value?.hostnames.length ?? 0
  dialog.warning({
    title: '刪除 Tunnel',
    content: `確定刪除「${tunnel.value?.name}」？將一併刪除 ${count} 個公開網址與所有設定版本。`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/tunnels/{tunnel_id}', { params: { path: { tunnel_id: props.id } } }))
      router.push('/tunnels')
    },
  })
}

function removeHostname(h: Hostname) {
  dialog.warning({
    title: '刪除公開網址',
    content: `確定刪除 ${h.hostname}？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      await unwrap(api.DELETE('/api/tunnel-hostnames/{hostname_id}', { params: { path: { hostname_id: h.id } } }))
      await load()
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
          </li>
        </ul>
      </section>

      <section class="panel" aria-labelledby="hosts-title">
        <div class="section-head">
          <h2 id="hosts-title" class="section-title">公開網址</h2>
          <NButton size="small" @click="hostnameDialog = { show: true, target: null }">新增公開網址</NButton>
        </div>
        <p v-if="tunnel.hostnames.length === 0" class="muted">尚無公開網址。</p>
        <ul class="hosts" data-testid="hostname-list">
          <li v-for="h in tunnel.hostnames" :key="h.id">
            <div class="host-head">
              <a :href="`https://${h.hostname}`" target="_blank" rel="noopener" class="hostname">{{ h.hostname }}</a>
              <NTag v-if="h.access_protected" size="small" type="success" :bordered="false">Access 保護</NTag>
              <span class="muted small">內部位址 {{ h.internal_address }}</span>
              <span class="spacer" />
              <NButton size="tiny" quaternary @click="hostnameDialog = { show: true, target: h }">編輯</NButton>
              <NButton size="tiny" quaternary type="error" @click="removeHostname(h)">刪除</NButton>
            </div>
            <ol class="path" aria-label="對外路徑" data-testid="exposure-path">
              <li v-for="seg in paths[h.id] ?? []" :key="`${seg.kind}-${seg.id}`">
                <RouterLink :to="seg.link">{{ seg.label }}</RouterLink>
              </li>
            </ol>
            <p v-for="seg in (paths[h.id] ?? []).filter((x) => x.note)" :key="`note-${seg.kind}-${seg.id}`" class="review" data-testid="path-review">{{ seg.note }}</p>
          </li>
        </ul>
      </section>

      <SnapshotPanel owner="tunnel" :owner-id="tunnel.id" @saved="load" />

      <TunnelDialog v-model:show="editing" :tunnel="tunnel" :devices="devices" @saved="load" />
      <HostnameDialog v-model:show="hostnameDialog.show" :tunnel-id="tunnel.id" :hostname="hostnameDialog.target" :services="services" :sites="sites" @saved="load" />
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

/* 手選服務與 Nginx 根路徑規則不一致：提示待核對，不改寫既有關聯 */
.review {
  margin: 6px 0 0;
  color: var(--amber-ink);
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 2px 8px;
  font-size: var(--text-aux);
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
