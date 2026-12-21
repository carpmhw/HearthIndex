import { ref, watchEffect } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { onUnauthorized } from './api/client'
import { refreshSession, session } from './session'

declare module 'vue-router' {
  interface RouteMeta {
    // 瀏覽器分頁標題的頁面名稱
    title?: string
  }
}

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/setup', component: () => import('./pages/AuthPage.vue'), props: { mode: 'setup' }, meta: { public: true, title: '建立管理員' } },
    { path: '/login', component: () => import('./pages/AuthPage.vue'), props: { mode: 'login' }, meta: { public: true, title: '登入' } },
    {
      path: '/',
      component: () => import('./layouts/AppLayout.vue'),
      children: [
        { path: '', component: () => import('./pages/HomePage.vue'), meta: { title: '首頁' } },
        { path: 'devices', component: () => import('./pages/DeviceListPage.vue'), meta: { title: '設備' } },
        { path: 'devices/pending', component: () => import('./pages/PendingPage.vue'), meta: { title: '待補資料' } },
        { path: 'devices/new', component: () => import('./pages/DeviceFormPage.vue'), meta: { title: '新增設備' } },
        { path: 'devices/:id(\\d+)', component: () => import('./pages/DeviceDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: '設備詳細' } },
        // 複製設備：sourceId 是來源，不是編輯對象；新設備只在送出時建立
        { path: 'devices/:sourceId(\\d+)/duplicate', component: () => import('./pages/DeviceFormPage.vue'), props: (r) => ({ sourceId: Number(r.params.sourceId) }), meta: { title: '複製設備' } },
        { path: 'devices/:id(\\d+)/edit', component: () => import('./pages/DeviceFormPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: '編輯設備' } },
        { path: 'networks', component: () => import('./pages/NetworksPage.vue'), meta: { title: '網段與 IP' } },
        { path: 'discovered', component: () => import('./pages/DiscoveredPage.vue'), meta: { title: '待確認設備' } },
        { path: 'renewals', component: () => import('./pages/RenewalsPage.vue'), meta: { title: '到期項目' } },
        { path: 'scan', component: () => import('./pages/ScanPage.vue'), meta: { title: '掃描' } },
        { path: 'services', component: () => import('./pages/ServicesPage.vue'), meta: { title: '服務' } },
        { path: 'services/:id(\\d+)', component: () => import('./pages/ServiceDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: '服務詳細' } },
        { path: 'nginx-sites', component: () => import('./pages/NginxSitesPage.vue'), meta: { title: 'Nginx 站台' } },
        { path: 'nginx-sites/:id(\\d+)', component: () => import('./pages/NginxSiteDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: 'Nginx 站台詳細' } },
        { path: 'access', component: () => import('./pages/AccessEndpointsPage.vue'), meta: { title: '存取網址' } },
        { path: 'access/:id(\\d+)', component: () => import('./pages/AccessEndpointDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: '存取網址詳細' } },
        { path: 'tunnels', component: () => import('./pages/TunnelsPage.vue'), meta: { title: 'Cloudflare Tunnel' } },
        { path: 'tunnels/:id(\\d+)', component: () => import('./pages/TunnelDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }), meta: { title: 'Tunnel 詳細' } },
        { path: 'ip-overview', component: () => import('./pages/IpOverviewPage.vue'), meta: { title: 'IP 總覽' } },
        { path: 'graphs/:kind?', component: () => import('./pages/GraphsPage.vue'), props: (r) => ({ kind: (r.params.kind as string) || 'hosts' }), meta: { title: '關聯圖' } },
        { path: 'notifications', component: () => import('./pages/NotificationsPage.vue'), meta: { title: '通知' } },
        { path: 'device-types', component: () => import('./pages/DeviceTypesPage.vue'), meta: { title: '設備類型' } },
        { path: 'dependency-kinds', component: () => import('./pages/DependencyKindsPage.vue'), meta: { title: '關聯類型' } },
        { path: 'import', component: () => import('./pages/ImportPage.vue'), meta: { title: '匯入 Excel' } },
        { path: 'export', component: () => import('./pages/ExportPage.vue'), meta: { title: '匯出備份' } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

// 路由守衛：尚未設定管理員只能進設定頁、未登入只能進登入頁；已登入時不再顯示這兩頁。
router.beforeEach(async (to) => {
  if (!session.loaded) await refreshSession()
  if (session.setupRequired) return to.path === '/setup' ? true : '/setup'
  if (!session.authenticated) return to.path === '/login' ? true : { path: '/login', query: to.fullPath !== '/' ? { next: to.fullPath } : {} }
  if (to.meta.public) return '/'
  return true
})

// 任何 API 回 401（session 逾期或被重設）時回到登入頁，並記住原本的位置。
onUnauthorized(() => {
  session.authenticated = false
  const current = router.currentRoute.value
  if (!current.meta.public) router.push({ path: '/login', query: { next: current.fullPath } })
})

// 詳細頁載入資料後提供的名稱（目前只有設備詳情），連同提供時的路徑；
// 路由一換就對不上，不會殘留在其他頁或下一台設備的標題，也不必依賴頁面卸載的時機清除
export const pageDetail = ref<{ path: string; name: string } | null>(null)

// 瀏覽器分頁標題：currentRoute 只在導覽完成後更新，轉向（例如登入保護）時以最終路由的頁名為準；查詢參數不寫入標題
watchEffect(() => {
  const route = router.currentRoute.value
  const detail = pageDetail.value?.path === route.path ? pageDetail.value.name : null
  document.title = [detail, route.meta.title, 'HearthIndex'].filter(Boolean).join('｜')
})
