<script setup lang="ts">
import { NButton, NDrawer, NDrawerContent, useMessage } from 'naive-ui'
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useIsMobile } from '../composables/useIsMobile'
import { logout, session } from '../session'

// 導覽依用途分組；項目變多後分組比一長串連結容易找。
const NAV_GROUPS = [
  { title: '總覽', items: [{ to: '/', label: '首頁', exact: true }, { to: '/graphs', label: '關聯圖' }] },
  {
    title: '設備',
    items: [
      { to: '/devices', label: '設備' },
      { to: '/discovered', label: '待確認設備' },
      { to: '/renewals', label: '到期項目' },
    ],
  },
  {
    title: '網路',
    items: [
      { to: '/networks', label: '網段與分區' },
      { to: '/ip-overview', label: 'IP 總覽' },
      { to: '/scan', label: '掃描' },
    ],
  },
  {
    title: '服務',
    items: [
      { to: '/services', label: '服務' },
      { to: '/nginx-sites', label: 'Nginx 站台' },
      { to: '/tunnels', label: 'Cloudflare Tunnel' },
    ],
  },
  {
    title: '系統',
    items: [
      { to: '/notifications', label: '通知' },
      { to: '/device-types', label: '設備類型' },
      { to: '/import', label: '匯入 Excel' },
      { to: '/export', label: '匯出備份' },
    ],
  },
]

const route = useRoute()
const router = useRouter()
const message = useMessage()
const isMobile = useIsMobile()
const drawerOpen = ref(false)

// 換頁後自動收起手機選單。
watch(() => route.fullPath, () => {
  drawerOpen.value = false
})

// 判斷導覽項目是否為目前頁面；首頁需完全相符，其他以前綴判斷（設備詳細頁也算在「設備」）。
function isActive(item: { to: string; exact?: boolean }): boolean {
  return item.exact ? route.path === item.to : route.path.startsWith(item.to)
}

// 登出後回登入頁。
async function onLogout() {
  try {
    await logout()
  } catch {
    message.error('登出失敗，請重新整理後再試')
    return
  }
  router.push('/login')
}
</script>

<template>
  <div class="shell">
    <header v-if="isMobile" class="topbar">
      <button class="menu-button" aria-label="開啟選單" @click="drawerOpen = true">
        <span /><span /><span />
      </button>
      <RouterLink to="/" class="wordmark">HearthIndex</RouterLink>
    </header>

    <aside v-else class="sidebar">
      <RouterLink to="/" class="wordmark">HearthIndex</RouterLink>
      <nav class="nav" aria-label="主選單">
        <div v-for="group in NAV_GROUPS" :key="group.title" class="nav-group">
          <div class="nav-title">{{ group.title }}</div>
          <RouterLink v-for="item in group.items" :key="item.to" :to="item.to" class="nav-link" :class="{ active: isActive(item) }">
            {{ item.label }}
          </RouterLink>
        </div>
      </nav>
      <div class="account">
        <span class="muted">{{ session.username }}</span>
        <NButton size="small" quaternary @click="onLogout">登出</NButton>
      </div>
    </aside>

    <NDrawer v-model:show="drawerOpen" placement="left" :width="260">
      <NDrawerContent title="HearthIndex" closable>
        <nav class="nav drawer-nav" aria-label="主選單">
          <div v-for="group in NAV_GROUPS" :key="group.title" class="nav-group">
            <div class="nav-title">{{ group.title }}</div>
            <RouterLink v-for="item in group.items" :key="item.to" :to="item.to" class="nav-link" :class="{ active: isActive(item) }">
              {{ item.label }}
            </RouterLink>
          </div>
        </nav>
        <template #footer>
          <div class="account drawer-account">
            <span class="muted">{{ session.username }}</span>
            <NButton size="small" @click="onLogout">登出</NButton>
          </div>
        </template>
      </NDrawerContent>
    </NDrawer>

    <main class="content">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
}

.sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding: 20px 14px;
  overflow-y: auto;
  background: var(--brand);
  color: #e8eef6;
}

.wordmark {
  font-weight: 700;
  font-size: 1.15rem;
  letter-spacing: 0.02em;
  color: inherit;
  padding: 0 10px;
}

.wordmark:hover {
  text-decoration: none;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav-group + .nav-group {
  margin-top: 10px;
}

.nav-title {
  padding: 0 10px 2px;
  font-size: 0.78rem;
  color: #93a6bf;
}

.drawer-nav .nav-title {
  color: var(--ink-soft);
}

.nav-link {
  display: block;
  padding: 6px 10px;
  border-radius: 6px;
  color: inherit;
}

.nav-link:hover {
  text-decoration: none;
  background: rgb(255 255 255 / 0.08);
}

.nav-link.active {
  background: rgb(255 255 255 / 0.16);
  font-weight: 600;
}

.sidebar .account {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px;
}

.sidebar .account .muted {
  color: #b5c3d6;
}

.sidebar :deep(.n-button) {
  color: #e8eef6;
}

.content {
  padding: 28px 32px 48px;
  max-width: 1240px;
  width: 100%;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 52px;
  padding: 0 8px;
  background: var(--brand);
  color: #e8eef6;
}

.menu-button {
  display: grid;
  gap: 4px;
  place-content: center;
  width: 44px;
  height: 44px;
  background: none;
  border: 0;
  cursor: pointer;
}

.menu-button span {
  display: block;
  width: 20px;
  height: 2px;
  background: #e8eef6;
}

/* 抽屜內的導覽沿用淺色底 */
.drawer-nav .nav-link {
  color: var(--ink);
}

.drawer-nav .nav-link:hover,
.drawer-nav .nav-link.active {
  background: #e7eef7;
}

.drawer-account {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}

@media (max-width: 767px) {
  .shell {
    display: block;
  }

  .content {
    padding: 16px 14px 40px;
  }
}
</style>
