<script setup lang="ts">
import { ChevronBackOutline } from '@vicons/ionicons5'
import { NButton, NIcon, NSkeleton, useDialog, useMessage } from 'naive-ui'
import { h, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import ImpactDialog from '../components/ImpactDialog.vue'
import LocationDialog from '../components/LocationDialog.vue'
import NginxSiteDialog from '../components/NginxSiteDialog.vue'
import SnapshotPanel from '../components/SnapshotPanel.vue'
import { SSL_LABELS, formatDateTime, portLabel } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const site = ref<Schemas['NginxSiteOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const services = ref<Schemas['ServiceOut'][]>([])
// 經過此站台的存取路徑；刪除規則前用來列出會失去對應服務的網址
const siteRoutes = ref<Schemas['RouteOut'][]>([])
const editing = ref(false)
const impactOpen = ref(false)
const locationDialog = ref({ show: false, target: null as Schemas['LocationOut'] | null })

// 重新載入站台（快照存檔後更新修改時間）。
async function load() {
  site.value = await unwrap(api.GET('/api/nginx-sites/{site_id}', { params: { path: { site_id: props.id } } }))
}

onMounted(async () => {
  await load()
  const [d, s, e] = await Promise.all([unwrap(api.GET('/api/devices')), unwrap(api.GET('/api/services')), unwrap(api.GET('/api/access-endpoints'))])
  devices.value = d
  services.value = s
  siteRoutes.value = e.flatMap((x) => x.routes).filter((r) => r.nginx_site?.id === props.id)
})

// 經此站台、由指定規則決定服務的有效網址（含展開的子網址），去重
function affectedUrls(locationId: number): string[] {
  return [...new Set(siteRoutes.value.flatMap((r) => r.targets).filter((t) => t.location?.id === locationId).map((t) => t.url))]
}

// 刪除一條規則；先列出受影響的對象：綁定的服務會失去這筆反向代理，
// 經此站台且目前由這條規則決定服務的存取網址會失去對應服務。其他規則不受影響。
function removeLocation(location: Schemas['LocationOut']) {
  const effects = [
    location.service ? `服務「${location.service.name}」的反向代理將不再列出此規則。` : null,
    affectedUrls(location.id).length ? `存取網址（${affectedUrls(location.id).join('、')}）將不再經此規則對應服務。` : null,
  ].filter((line): line is string => line !== null)
  dialog.warning({
    title: '刪除 Location 規則',
    content: () => [`確定刪除規則「${location.path}」？`, ...effects].map((line) => h('p', { class: 'dialog-line' }, line)),
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/nginx-locations/{location_id}', { params: { path: { location_id: location.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      await load()
    },
  })
}

function remove() {
  dialog.warning({
    title: '刪除站台',
    content: `確定刪除「${site.value?.server_name}」與其所有設定版本？`,
    positiveText: '刪除',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await unwrap(api.DELETE('/api/nginx-sites/{site_id}', { params: { path: { site_id: props.id } } }))
      } catch (e) {
        if (!(e instanceof ApiError)) throw e
        message.error(e.message, { duration: 6000 })
        return
      }
      router.push('/nginx-sites')
    },
  })
}
</script>

<template>
  <!-- 回到清單的目的地固定，不依賴瀏覽紀錄；從服務、書籤或其他頁進入都回到同一份清單，載入中也可使用 -->
  <div class="stack">
    <RouterLink to="/nginx-sites" class="back">
      <NIcon :component="ChevronBackOutline" />
      回到清單
    </RouterLink>
    <NSkeleton v-if="!site" text :repeat="6" />
    <template v-else>
      <div class="page-head">
        <div>
          <h1 class="page-title">{{ site.server_name }}:{{ site.listen_port }}</h1>
          <div class="muted">Nginx 站台<template v-if="site.modified_at">，設定修改於 {{ formatDateTime(site.modified_at) }}</template></div>
        </div>
        <div class="actions">
          <NButton @click="editing = true">編輯</NButton>
          <NButton @click="impactOpen = true">故障影響</NButton>
          <NButton type="error" ghost @click="remove">刪除</NButton>
        </div>
      </div>
      <section class="panel">
        <dl class="facts">
          <div><dt>執行主機</dt><dd><RouterLink :to="`/devices/${site.host.id}`">{{ site.host.name }}</RouterLink></dd></div>
          <div><dt>SSL 憑證來源</dt><dd>{{ SSL_LABELS[site.ssl_source] }}</dd></div>
          <div><dt>設定檔路徑</dt><dd class="mono">{{ site.config_path ?? '—' }}</dd></div>
        </dl>
        <p v-if="site.notes" class="notes">{{ site.notes }}</p>
      </section>
      <section class="panel" aria-labelledby="locations-title">
        <div class="section-head">
          <h2 id="locations-title" class="section-title">Location 規則</h2>
          <NButton size="small" @click="locationDialog = { show: true, target: null }">新增規則</NButton>
        </div>
        <p v-if="site.locations.length === 0" class="muted">尚無規則。新增 <code>/</code> 等路徑，記錄各自轉到哪個服務或位址。</p>
        <ul v-else class="locations" data-testid="location-list">
          <li v-for="l in site.locations" :key="l.id">
            <div class="location-head">
              <code class="path">{{ l.path }}</code>
              <span class="spacer" />
              <NButton size="tiny" quaternary :aria-label="`編輯規則 ${l.path}`" @click="locationDialog = { show: true, target: l }">編輯</NButton>
              <NButton size="tiny" quaternary type="error" :aria-label="`刪除規則 ${l.path}`" @click="removeLocation(l)">刪除</NButton>
            </div>
            <dl class="target">
              <div><dt>服務</dt><dd><RouterLink v-if="l.service" :to="`/services/${l.service.id}`">{{ l.service.name }}</RouterLink><template v-else>未指定</template></dd></div>
              <div v-if="l.service_port"><dt>目標連接埠</dt><dd>{{ portLabel(l.service_port) }}</dd></div>
              <div><dt>upstream</dt><dd class="mono">{{ l.upstream ?? '—' }}</dd></div>
            </dl>
            <p v-if="l.notes" class="notes small">{{ l.notes }}</p>
          </li>
        </ul>
      </section>
      <SnapshotPanel owner="nginx" :owner-id="site.id" @saved="load" />
      <ImpactDialog v-model:show="impactOpen" kind="nginx" :id="site.id" :name="`${site.server_name}:${site.listen_port}`" />
      <NginxSiteDialog v-model:show="editing" :site="site" :devices="devices" @saved="(s) => (site = s)" />
      <LocationDialog v-model:show="locationDialog.show" :site-id="site.id" :location="locationDialog.target" :services="services" @saved="load" />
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
  gap: 8px;
}

.locations {
  list-style: none;
  margin: 0;
  padding: 0;
}

.locations > li {
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.location-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

/* 路徑照登記值以等寬字呈現，大小寫與尾斜線一目了然 */
.path {
  font-family: var(--font-mono);
  font-weight: 600;
  word-break: break-all;
}

.spacer {
  flex: 1;
}

.target {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 4px 24px;
  margin: 6px 0 0;
}

.target dt {
  font-size: var(--text-aux);
  color: var(--ink-soft);
}

.target dd {
  margin: 0;
  word-break: break-all;
}

.small {
  margin-top: 6px;
  font-size: var(--text-sm);
}
</style>
