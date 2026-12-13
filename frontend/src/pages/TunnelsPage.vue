<script setup lang="ts">
import { NButton, NSkeleton } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, unwrap, type Schemas } from '../api/client'
import TunnelDialog from '../components/TunnelDialog.vue'

const router = useRouter()
const tunnels = ref<Schemas['TunnelOut'][] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const dialog = ref(false)

onMounted(async () => {
  const [t, d] = await Promise.all([unwrap(api.GET('/api/tunnels')), unwrap(api.GET('/api/devices'))])
  tunnels.value = t
  devices.value = d
})
</script>

<template>
  <div class="stack">
    <div class="page-head">
      <h1 class="page-title">Cloudflare Tunnel</h1>
      <NButton type="primary" @click="dialog = true">新增 Tunnel</NButton>
    </div>
    <p class="muted">手動記錄 Tunnel 與公開網址，不串接 Cloudflare API，也不保存任何 Tunnel 憑證。</p>
    <NSkeleton v-if="!tunnels" text :repeat="4" />
    <div v-else-if="tunnels.length === 0" class="panel muted">還沒有 Tunnel 紀錄。</div>
    <ul v-else class="list">
      <li v-for="t in tunnels" :key="t.id" class="panel">
        <div class="head">
          <RouterLink :to="`/tunnels/${t.id}`" class="name">{{ t.name }}</RouterLink>
          <span class="muted">於 {{ [...new Set(t.connectors.map((c) => c.device.name))].join('、') }}</span>
        </div>
        <ul class="hosts">
          <li v-for="h in t.hostnames" :key="h.id">
            {{ h.hostname }}<span class="muted"> → {{ h.nginx_site ? `Nginx ${h.nginx_site.name} → ` : '' }}{{ h.service?.name ?? h.internal_address }}</span>
          </li>
          <li v-if="t.hostnames.length === 0" class="muted">尚無公開網址</li>
        </ul>
      </li>
    </ul>
    <TunnelDialog v-model:show="dialog" :tunnel="null" :devices="devices" @saved="(t) => router.push(`/tunnels/${t.id}`)" />
  </div>
</template>

<style scoped>
.list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.head {
  display: flex;
  align-items: baseline;
  gap: 12px;
}

.name {
  font-weight: 600;
  font-size: 16px;
}

.hosts {
  margin: 8px 0 0;
  padding-left: 18px;
  font-size: var(--text-sm);
  word-break: break-all;
}
</style>
