<script setup lang="ts">
import { NButton, NSkeleton, NTag } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import NginxSiteDialog from '../components/NginxSiteDialog.vue'
import { SSL_LABELS, formatDateTime } from '../utils/format'

const router = useRouter()
const sites = ref<Schemas['NginxSiteOut'][] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const services = ref<Schemas['ServiceOut'][]>([])
const dialog = ref(false)

onMounted(async () => {
  const [s, d, sv] = await Promise.all([
    unwrap(api.GET('/api/nginx-sites')),
    unwrap(api.GET('/api/devices')),
    unwrap(api.GET('/api/services')),
  ])
  sites.value = s
  devices.value = d
  services.value = sv
})
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">Nginx 站台</h1>
      <NButton type="primary" @click="dialog = true">新增站台</NButton>
    </div>
    <p class="muted">手動記錄反向代理設定。Tunnel 公開網址經由站台時，可串出「公開網址 → Tunnel → Nginx → 服務」整條路徑。</p>
    <NSkeleton v-if="!sites" text :repeat="4" />
    <div v-else-if="sites.length === 0" class="panel muted">還沒有 Nginx 站台紀錄。</div>
    <ul v-else class="panel list" data-testid="site-list">
      <li v-for="s in sites" :key="s.id">
        <div class="main">
          <RouterLink :to="`/nginx-sites/${s.id}`" class="name">{{ s.server_name }}:{{ s.listen_port }}</RouterLink>
          <NTag size="small" :bordered="false">{{ SSL_LABELS[s.ssl_source] }}</NTag>
        </div>
        <div class="muted meta">
          {{ s.host.name }}<template v-if="s.upstream"> → {{ s.upstream.name }}</template>
          <template v-if="s.modified_at">，修改於 {{ formatDateTime(s.modified_at) }}</template>
        </div>
      </li>
    </ul>
    <NginxSiteDialog v-model:show="dialog" :site="null" :devices="devices" :services="services" @saved="(s) => router.push(`/nginx-sites/${s.id}`)" />
  </div>
</template>

<style scoped>
.list {
  list-style: none;
  margin: 0;
}

.list li {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 16px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}

.list li:last-child {
  border-bottom: 0;
}

.main {
  display: flex;
  align-items: center;
  gap: 8px;
}

.name {
  font-weight: 600;
}

.meta {
  font-size: var(--text-sm);
}
</style>
