<script setup lang="ts">
import { NButton, NInput, NSelect, NSkeleton, NTag } from 'naive-ui'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import ServiceDialog from '../components/ServiceDialog.vue'
import { DEPLOY_LABELS, EXPOSURE_LABELS, toOptions } from '../utils/format'

type Service = Schemas['ServiceOut']

const router = useRouter()
const services = ref<Service[] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const dialog = ref(false)
const filters = reactive({
  q: '',
  host_device_id: null as number | null,
  deploy_method: null as Service['deploy_method'] | null,
  exposure: null as Service['exposure'] | null,
})

// 依篩選條件查詢服務。
async function load() {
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
      <NSelect v-model:value="filters.host_device_id" :options="hostOptions" placeholder="執行主機" clearable filterable class="filter" />
      <NSelect v-model:value="filters.deploy_method" :options="toOptions(DEPLOY_LABELS)" placeholder="部署方式" clearable class="filter" />
      <NSelect v-model:value="filters.exposure" :options="toOptions(EXPOSURE_LABELS)" placeholder="對外方式" clearable class="filter" />
    </div>

    <NSkeleton v-if="!services" text :repeat="4" />
    <div v-else-if="services.length === 0" class="panel muted">沒有符合條件的服務。</div>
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
