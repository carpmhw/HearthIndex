<script setup lang="ts">
import { NAlert, NButton, NSkeleton, NTag, useDialog, useMessage } from 'naive-ui'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, api, unwrap, type Schemas } from '../api/client'
import ServiceDialog from '../components/ServiceDialog.vue'
import { DEPLOY_LABELS, EXPOSURE_LABELS } from '../utils/format'

const props = defineProps<{ id: number }>()
const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const service = ref<Schemas['ServiceOut'] | null>(null)
const devices = ref<Schemas['DeviceOut'][]>([])
const editing = ref(false)

// 載入服務與可選的執行主機。
async function load() {
  service.value = await unwrap(api.GET('/api/services/{service_id}', { params: { path: { service_id: props.id } } }))
}

onMounted(async () => {
  await load()
  devices.value = await unwrap(api.GET('/api/devices'))
})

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
      router.push('/services')
    },
  })
}
</script>

<template>
  <NSkeleton v-if="!service" text :repeat="6" />
  <div v-else class="stack">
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
        <li v-for="p in service.reverse_proxies" :key="p.id">
          <RouterLink :to="`/nginx-sites/${p.id}`">{{ p.server_name }}:{{ p.listen_port }}</RouterLink>
          <span class="muted">於 {{ p.host_name }}</span>
        </li>
      </ul>
    </section>

    <ServiceDialog v-model:show="editing" :service="service" :devices="devices" @saved="(s) => (service = s)" />
  </div>
</template>

<style scoped>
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
