<script setup lang="ts">
import { NButton, NInput, NSelect, NSkeleton, NTag } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import ServiceDialog from '../components/ServiceDialog.vue'
import { DEPLOY_LABELS, EXPOSURE_LABELS, toOptions } from '../utils/format'

type Service = Schemas['ServiceOut']

const router = useRouter()
const services = ref<Service[] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const dialog = ref(false)
// 最近一次查詢失敗的訊息；成功後清空。失敗時保留篩選，使用者可重試或修改條件
const loadError = ref<string | null>(null)
const filters = reactive({
  q: '',
  host_device_id: null as number | null,
  deploy_method: null as Service['deploy_method'] | null,
  exposure: null as Service['exposure'] | null,
})

// 依篩選條件查詢服務；這裡是頁面與 API 的邊界，失敗時改顯示錯誤與重試，而不是讓清單停在載入中。
async function load() {
  loadError.value = null
  try {
    services.value = await unwrap(
      api.GET('/api/services', {
        params: {
          query: {
            q: filters.q,
            host_device_id: filters.host_device_id ?? undefined,
            deploy_method: filters.deploy_method ?? undefined,
            exposure: filters.exposure ?? undefined,
          },
        },
      }),
    )
  } catch (e) {
    loadError.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
  }
}

// 是否有任何搜尋或篩選條件；用來區分「完全沒有紀錄」與「查無符合」
const filtering = computed(() => !!filters.q.trim() || filters.host_device_id !== null || filters.deploy_method !== null || filters.exposure !== null)

// 清除搜尋與篩選，回到全部服務
function clearFilters() {
  Object.assign(filters, { q: '', host_device_id: null, deploy_method: null, exposure: null })
}

watch(filters, load, { deep: true })
onMounted(async () => {
  await load()
  devices.value = await unwrap(api.GET('/api/devices'))
})

const hostOptions = computed(() => devices.value.map((d) => ({ label: d.name, value: d.id })))
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">服務</h1>
      <NButton type="primary" @click="dialog = true">新增服務</NButton>
    </div>
    <p class="muted">家中與 VPS 上架設的服務。公開網址由 Cloudflare Tunnel 紀錄帶入，反向代理由 Nginx 站台帶入。</p>

    <div class="panel filters">
      <NInput v-model:value="filters.q" placeholder="搜尋名稱或公開網址" clearable class="grow" :input-props="{ 'aria-label': '搜尋服務' }" />
      <NSelect v-model:value="filters.host_device_id" :options="hostOptions" data-control-label="執行主機" placeholder="執行主機" clearable filterable class="filter" />
      <NSelect v-model:value="filters.deploy_method" :options="toOptions(DEPLOY_LABELS)" data-control-label="部署方式" placeholder="部署方式" clearable class="filter" />
      <NSelect v-model:value="filters.exposure" :options="toOptions(EXPOSURE_LABELS)" data-control-label="對外方式" placeholder="對外方式" clearable class="filter" />
    </div>

    <div v-if="loadError" class="panel state" role="alert" data-testid="services-error">
      <span>無法載入服務：{{ loadError }}</span>
      <NButton @click="load">重試</NButton>
    </div>
    <div v-else-if="!services" data-testid="services-loading"><NSkeleton text :repeat="4" /></div>
    <div v-else-if="services.length === 0 && filtering" class="panel state muted" data-testid="services-no-match">
      <span>查無符合條件的服務，請調整搜尋或篩選條件。</span>
      <NButton @click="clearFilters">清除條件</NButton>
    </div>
    <div v-else-if="services.length === 0" class="panel muted" data-testid="services-empty">還沒有服務紀錄。按「新增服務」登記第一個服務。</div>
    <ul v-else class="list" data-testid="service-list">
      <li v-for="s in services" :key="s.id" class="panel item">
        <div class="head">
          <RouterLink :to="`/services/${s.id}`" class="name">{{ s.name }}</RouterLink>
          <NTag size="small" :bordered="false">{{ DEPLOY_LABELS[s.deploy_method] }}</NTag>
          <NTag size="small" :type="s.exposure === 'none' ? 'default' : 'info'" :bordered="false">{{ EXPOSURE_LABELS[s.exposure] }}</NTag>
        </div>
        <div class="muted meta">
          <RouterLink :to="`/devices/${s.host.id}`">{{ s.host.name }}</RouterLink><template v-if="s.port">:{{ s.port }}</template>
        </div>
        <div v-if="s.public_urls.length || s.direct_public_url" class="urls">
          <a v-for="u in s.public_urls" :key="u.hostname_id" :href="`https://${u.hostname}`" target="_blank" rel="noopener">{{ u.hostname }}</a>
          <a v-if="s.direct_public_url" :href="s.direct_public_url" target="_blank" rel="noopener">{{ s.direct_public_url }}</a>
        </div>
        <p v-if="s.missing_tunnel_hostname" class="warn">尚未設定 Tunnel 公開網址</p>
      </li>
    </ul>

    <ServiceDialog v-model:show="dialog" :service="null" :devices="devices" @saved="(s) => router.push(`/services/${s.id}`)" />
  </div>
</template>

<style scoped>
/* 讀取失敗與查無符合：說明在左、可執行的操作在右，窄螢幕換行 */
.state {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.grow {
  flex: 1 1 240px;
}

.filter {
  width: 160px;
}

.list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}

.item {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.name {
  font-weight: 600;
  font-size: 16px;
  margin-right: 4px;
}

.meta {
  font-size: var(--text-sm);
}

.urls {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--text-sm);
  word-break: break-all;
}

.warn {
  margin: 0;
  color: var(--amber-ink);
  background: var(--amber-soft);
  border-radius: 4px;
  padding: 2px 8px;
  font-size: var(--text-aux);
}

@media (max-width: 767px) {
  .filter {
    flex: 1 1 calc(50% - 5px);
    width: auto;
  }
}
</style>
