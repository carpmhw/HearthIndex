<script setup lang="ts">
import {
  AppsOutline,
  CalendarOutline,
  ChevronBackOutline,
  ChevronForwardOutline,
  CloudOutline,
  CloudUploadOutline,
  ContrastOutline,
  CubeOutline,
  DownloadOutline,
  GitCompareOutline,
  GitNetworkOutline,
  GridOutline,
  HardwareChipOutline,
  HelpCircleOutline,
  HomeOutline,
  LinkOutline,
  LogOutOutline,
  MoonOutline,
  NotificationsOutline,
  PricetagsOutline,
  RadioOutline,
  SearchOutline,
  SunnyOutline,
  SwapHorizontalOutline,
} from '@vicons/ionicons5'
import { NButton, NDrawer, NDrawerContent, NIcon, NTooltip, useMessage } from 'naive-ui'
import { computed, ref, watch, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppearanceSwitch from '../components/AppearanceSwitch.vue'
import GlobalSearchDialog from '../components/GlobalSearchDialog.vue'
import { useIsMobile } from '../composables/useIsMobile'
import { preferences } from '../preferences'
import { logout, session } from '../session'

type NavItem = { to: string; label: string; icon: Component; exact?: boolean }

// 導覽依用途分組；每項都有圖示，展開與收合時用同一套視覺。
const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: '總覽',
    items: [
      { to: '/', label: '首頁', icon: HomeOutline, exact: true },
      { to: '/graphs', label: '關聯圖', icon: GitNetworkOutline },
    ],
  },
  {
    title: '設備',
    items: [
      { to: '/devices', label: '設備', icon: HardwareChipOutline },
      { to: '/discovered', label: '待確認設備', icon: HelpCircleOutline },
      { to: '/renewals', label: '到期項目', icon: CalendarOutline },
    ],
  },
  {
    title: '網路',
    items: [
      { to: '/networks', label: '網段與分區', icon: GridOutline },
      { to: '/ip-overview', label: 'IP 總覽', icon: AppsOutline },
      { to: '/scan', label: '掃描', icon: RadioOutline },
    ],
  },
  {
    title: '服務',
    items: [
      { to: '/services', label: '服務', icon: CubeOutline },
      { to: '/access', label: '存取網址', icon: LinkOutline },
      { to: '/nginx-sites', label: 'Nginx 站台', icon: SwapHorizontalOutline },
      { to: '/tunnels', label: 'Cloudflare Tunnel', icon: CloudOutline },
    ],
  },
  {
    title: '系統',
    items: [
      { to: '/notifications', label: '通知', icon: NotificationsOutline },
      { to: '/device-types', label: '設備類型', icon: PricetagsOutline },
      { to: '/dependency-kinds', label: '關聯類型', icon: GitCompareOutline },
      { to: '/import', label: '匯入 Excel', icon: CloudUploadOutline },
      { to: '/export', label: '匯出備份', icon: DownloadOutline },
    ],
  },
]

const APPEARANCE_LABELS = { light: '淺色', system: '跟隨系統', dark: '深色' } as const
const APPEARANCE_ICONS = { light: SunnyOutline, system: ContrastOutline, dark: MoonOutline } as const

const route = useRoute()
const router = useRouter()
const message = useMessage()
const isMobile = useIsMobile()
const drawerOpen = ref(false)
const search = ref<InstanceType<typeof GlobalSearchDialog>>()
const collapsed = computed(() => preferences.sidebar.value === 'collapsed')
// 收合時目前顯示名稱提示的項目；滑鼠移入或鍵盤聚焦都會顯示，因此用手動控制而非 Naive 的單一觸發方式。
const tip = ref<string | null>(null)

// 換頁後自動收起手機選單。
watch(() => route.fullPath, () => {
  drawerOpen.value = false
})

// 判斷導覽項目是否為目前頁面；首頁需完全相符，其他以前綴判斷（設備詳細頁也算在「設備」）。
function isActive(item: { to: string; exact?: boolean }): boolean {
  return item.exact ? route.path === item.to : route.path.startsWith(item.to)
}

function toggleSidebar() {
  preferences.setSidebar(collapsed.value ? 'expanded' : 'collapsed')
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
  <div class="shell" :class="{ 'is-collapsed': collapsed && !isMobile }">
    <header v-if="isMobile" class="topbar">
      <button class="menu-button" aria-label="開啟選單" @click="drawerOpen = true">
        <span /><span /><span />
      </button>
      <RouterLink to="/" class="wordmark">HearthIndex</RouterLink>
      <button class="search-button mobile" aria-label="全域搜尋" @click="search?.open()">
        <NIcon :size="21" :component="SearchOutline" />
      </button>
    </header>

    <aside v-else class="sidebar" data-testid="sidebar">
      <RouterLink to="/" class="wordmark" aria-label="HearthIndex 首頁">
        <img src="/favicon.svg" alt="" class="logo" />
        <span v-if="!collapsed">HearthIndex</span>
      </RouterLink>

      <button class="search-button" aria-label="全域搜尋" title="全域搜尋 (Ctrl / ⌘ K)" @click="search?.open()">
        <NIcon :size="18" :component="SearchOutline" />
        <template v-if="!collapsed">全域搜尋 <kbd>Ctrl K</kbd></template>
      </button>
      <nav class="nav" aria-label="主選單">
        <div v-for="(group, index) in NAV_GROUPS" :key="group.title" class="nav-group">
          <hr v-if="collapsed && index > 0" class="nav-divider" />
          <div v-else-if="!collapsed" class="nav-title">{{ group.title }}</div>
          <NTooltip
            v-for="item in group.items"
            :key="item.to"
            placement="right"
            trigger="manual"
            :show="collapsed && tip === item.to"
          >
            <template #trigger>
              <RouterLink
                :to="item.to"
                class="nav-link"
                :class="{ active: isActive(item) }"
                :aria-label="collapsed ? item.label : undefined"
                :aria-current="isActive(item) ? 'page' : undefined"
                @mouseenter="tip = item.to"
                @mouseleave="tip = null"
                @focus="tip = item.to"
                @blur="tip = null"
              >
                <NIcon :component="item.icon" :size="18" class="nav-icon" />
                <span v-if="!collapsed">{{ item.label }}</span>
              </RouterLink>
            </template>
            {{ item.label }}
          </NTooltip>
        </div>
      </nav>

      <div class="footer">
        <template v-if="!collapsed">
          <div class="account">
            <span class="username">{{ session.username }}</span>
            <NButton size="small" quaternary class="nav-button" @click="onLogout">登出</NButton>
          </div>
          <AppearanceSwitch tone="nav" />
        </template>
        <template v-else>
          <NTooltip placement="right">
            <template #trigger>
              <button type="button" class="icon-button" aria-label="登出" @click="onLogout">
                <NIcon :component="LogOutOutline" :size="18" />
              </button>
            </template>
            登出（{{ session.username }}）
          </NTooltip>
          <NTooltip placement="right">
            <template #trigger>
              <button
                type="button"
                class="icon-button"
                :aria-label="`外觀：${APPEARANCE_LABELS[preferences.appearance.value]}`"
                @click="preferences.cycleAppearance()"
              >
                <NIcon :component="APPEARANCE_ICONS[preferences.appearance.value]" :size="18" />
              </button>
            </template>
            外觀：{{ APPEARANCE_LABELS[preferences.appearance.value] }}（點擊切換）
          </NTooltip>
        </template>
        <button
          type="button"
          class="icon-button collapse-button"
          :aria-label="collapsed ? '展開側欄' : '收合側欄'"
          :aria-expanded="!collapsed"
          @click="toggleSidebar"
        >
          <NIcon :component="collapsed ? ChevronForwardOutline : ChevronBackOutline" :size="16" />
          <span v-if="!collapsed">收合</span>
        </button>
      </div>
    </aside>

    <NDrawer v-model:show="drawerOpen" placement="left" :width="260">
      <NDrawerContent title="HearthIndex" closable>
        <nav class="nav drawer-nav" aria-label="主選單">
          <div v-for="group in NAV_GROUPS" :key="group.title" class="nav-group">
            <div class="nav-title">{{ group.title }}</div>
            <RouterLink
              v-for="item in group.items"
              :key="item.to"
              :to="item.to"
              class="nav-link"
              :class="{ active: isActive(item) }"
              :aria-current="isActive(item) ? 'page' : undefined"
            >
              <NIcon :component="item.icon" :size="18" class="nav-icon" />
              <span>{{ item.label }}</span>
            </RouterLink>
          </div>
        </nav>
        <template #footer>
          <div class="drawer-footer">
            <AppearanceSwitch tone="panel" />
            <div class="drawer-account">
              <span class="muted">{{ session.username }}</span>
              <NButton size="small" @click="onLogout">登出</NButton>
            </div>
          </div>
        </template>
      </NDrawerContent>
    </NDrawer>

    <main class="content">
      <!-- 站台與通道只在掛載時載入，搜尋切換同類紀錄時須重建詳情。 -->
      <RouterView :key="/^\/(nginx-sites|tunnels)\//.test(route.path) ? route.path : undefined" />
      <GlobalSearchDialog ref="search" />
    </main>
  </div>
</template>

<style scoped>
.shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  transition: grid-template-columns 0.15s ease;
}

.shell.is-collapsed {
  grid-template-columns: 56px minmax(0, 1fr);
}

.sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 18px 12px 14px;
  overflow-x: hidden;
  overflow-y: auto;
  /* 視窗不夠高時才會出現捲軸；系統預設的粗捲軸在側欄上很突兀 */
  scrollbar-width: thin;
  scrollbar-color: var(--nav-scrollbar) transparent;
  background: var(--nav-bg);
  border-right: 1px solid var(--line);
  color: var(--nav-ink);
}

.is-collapsed .sidebar {
  padding: 18px 8px 14px;
  align-items: center;
}

.wordmark {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  font-size: var(--text-section);
  letter-spacing: 0.02em;
  color: inherit;
  padding: 0 8px;
  white-space: nowrap;
}

.is-collapsed .wordmark {
  padding: 0;
}

.wordmark:hover {
  text-decoration: none;
}

.logo {
  width: 26px;
  height: 26px;
  flex: none;
}

.search-button {
  display: flex; align-items: center; justify-content: center; gap: 8px;
  min-height: 36px; width: 100%; font: inherit; cursor: pointer;
  background: var(--panel); color: var(--nav-ink); border: 1px solid var(--line); border-radius: 6px;
}
.search-button:hover { background: var(--nav-hover); }
.search-button.mobile { margin-left: auto; width: 44px; min-height: 44px; background: none; border: none; }
kbd { color: var(--ink-soft); font-size: var(--text-aux); }
.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
}

.nav-group + .nav-group {
  margin-top: 10px;
}

.nav-title {
  padding: 0 10px 2px;
  font-size: var(--text-aux);
  color: var(--nav-ink-soft);
}

/* 收合時分組標題改為細分隔線 */
.nav-divider {
  border: 0;
  border-top: 1px solid var(--line);
  margin: 0 6px 8px;
}

.nav-link {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  border-radius: 6px;
  color: inherit;
  white-space: nowrap;
  transition:
    background-color 0.15s ease,
    color 0.15s ease;
}

.is-collapsed .nav-link {
  justify-content: center;
  padding: 8px 0;
}

.nav-icon {
  flex: none;
}

.nav-link:hover {
  text-decoration: none;
  background: var(--nav-hover);
}

/* 目前頁面：淡主色底與主色文字；顯示名稱時文字同時加重 */
.nav-link.active {
  background: var(--nav-active);
  color: var(--nav-active-ink);
  font-weight: 600;
}

.footer {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
}

.is-collapsed .footer {
  align-items: center;
}

.account {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 8px;
}

.username {
  color: var(--nav-ink-soft);
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar :deep(.nav-button) {
  color: var(--nav-ink);
}

.icon-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 36px;
  height: 32px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--nav-ink-soft);
  font: inherit;
  font-size: var(--text-aux);
  cursor: pointer;
  transition:
    background-color 0.15s ease,
    color 0.15s ease;
}

.icon-button:hover {
  background: var(--nav-hover);
  color: var(--nav-ink);
}

.collapse-button {
  align-self: flex-start;
}

.is-collapsed .collapse-button {
  align-self: center;
}

/* 限寬以免寬螢幕上表格與篩選列拉得太開；超出上限時在側欄右側置中，左右留白相同 */
.content {
  padding: 28px 32px 48px;
  max-width: 1240px;
  width: 100%;
  margin-inline: auto;
}

/* 收合後騰出的寬度給內容區使用 */
.is-collapsed .content {
  max-width: 1404px;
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
  background: var(--nav-bg);
  border-bottom: 1px solid var(--line);
  color: var(--nav-ink);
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
  background: var(--nav-ink);
}

/* 抽屜在一般面板上，文字用內容色；目前項目與側欄同樣以淡主色底標示 */
.drawer-nav .nav-title {
  color: var(--ink-soft);
}

.drawer-nav .nav-link {
  color: var(--ink);
}

.drawer-nav .nav-link.active {
  color: var(--nav-active-ink);
}

.drawer-footer {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
}

.drawer-account {
  display: flex;
  align-items: center;
  justify-content: space-between;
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
