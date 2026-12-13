<script setup lang="ts">
import { ChevronBackOutline, ChevronForwardOutline } from '@vicons/ionicons5'
import { NAlert, NButton, NIcon, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import ServiceDialog from '../components/ServiceDialog.vue'
import { serviceListSession } from '../serviceListSession'
import { DEPLOY_LABELS, EXPOSURE_LABELS } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const service = ref<Schemas['ServiceOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const editing = ref(false)
// 服務已不存在（清單結果過期、別處已刪除）；只提供回清單重查，不自行跳到另一筆以免看錯對象
const missing = ref(false)

// 在最近清單結果中的位置；sessionStorage 是唯一來源，換服務時依新的 id 重新讀取
const position = computed(() => serviceListSession.neighbors(props.id))

// 載入目前 id 的服務。逐筆切換時舊請求可能較晚回來，回應時 id 已改變就丟棄；
// 只處理 404（顯示已不存在），其他錯誤照常往外拋。
async function load() {
  const id = props.id
  try {
    const result = await unwrap(api.GET('/api/services/{service_id}', { params: { path: { service_id: id } } }))
    if (id === props.id) service.value = result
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
    load()
  },
)

// 刪除服務；仍被公開網址或 Nginx 站台參照時顯示後端列出的參照者。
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
            <NTag size="small" :bordered="false">{{ EXPOSURE_LABELS[service.exposure] }}</NTag>
          </div>
        </div>
        <div class="actions">
          <NButton @click="editing = true">編輯</NButton>
          <NButton type="error" ghost @click="remove">刪除</NButton>
        </div>
      </div>

      <NAlert v-if="service.missing_tunnel_hostname" type="warning" :bordered="false">
        尚未設定 Tunnel 公開網址。請到 <RouterLink to="/tunnels">Cloudflare Tunnel</RouterLink> 新增公開網址並對應到此服務。
      </NAlert>

      <section class="panel">
        <dl class="facts">
          <div><dt>執行主機</dt><dd><RouterLink :to="`/devices/${service.host.id}`">{{ service.host.name }}</RouterLink></dd></div>
          <div><dt>Port</dt><dd>{{ service.port ?? '—' }}</dd></div>
          <div><dt>備份方式</dt><dd>{{ service.backup_method ?? '—' }}</dd></div>
          <div>
            <dt>監控網址</dt>
            <dd><a v-if="service.monitor_url" :href="service.monitor_url" target="_blank" rel="noopener">{{ service.monitor_url }}</a><template v-else>未設定</template></dd>
          </div>
        </dl>
        <p v-if="service.notes" class="notes">{{ service.notes }}</p>
      </section>

      <section class="panel" aria-labelledby="urls-title">
        <h2 id="urls-title" class="section-title">公開網址</h2>
        <p v-if="!service.public_urls.length && !service.direct_public_url" class="muted">不對外。</p>
        <ul class="plain" data-testid="service-urls">
          <li v-for="u in service.public_urls" :key="u.hostname_id">
            <a :href="`https://${u.hostname}`" target="_blank" rel="noopener">{{ u.hostname }}</a>
            <span class="muted">經 Tunnel <RouterLink :to="`/tunnels/${u.tunnel_id}`">{{ u.tunnel_name }}</RouterLink></span>
            <NTag v-if="u.access_protected" size="small" type="success" :bordered="false">Access 保護</NTag>
          </li>
          <li v-if="service.direct_public_url">
            <a :href="service.direct_public_url" target="_blank" rel="noopener">{{ service.direct_public_url }}</a>
            <span class="muted">直接開 Port</span>
          </li>
        </ul>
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

      <ServiceDialog v-model:show="editing" :service="service" :devices="devices" @saved="(s) => (service = s)" />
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

/* Location 路徑以等寬字呈現，保留大小寫與尾斜線的原樣 */
.location-path {
  font-family: var(--font-mono);
  font-size: var(--text-aux);
  word-break: break-all;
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
