import { createRouter, createWebHistory } from 'vue-router'
import { onUnauthorized } from './api/client'
import { refreshSession, session } from './session'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/setup', component: () => import('./pages/AuthPage.vue'), props: { mode: 'setup' }, meta: { public: true } },
    { path: '/login', component: () => import('./pages/AuthPage.vue'), props: { mode: 'login' }, meta: { public: true } },
    {
      path: '/',
      component: () => import('./layouts/AppLayout.vue'),
      children: [
        { path: '', component: () => import('./pages/HomePage.vue') },
        { path: 'devices', component: () => import('./pages/DeviceListPage.vue') },
        { path: 'devices/pending', component: () => import('./pages/PendingPage.vue') },
        { path: 'devices/new', component: () => import('./pages/DeviceFormPage.vue') },
        { path: 'devices/:id(\\d+)', component: () => import('./pages/DeviceDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }) },
        { path: 'devices/:id(\\d+)/edit', component: () => import('./pages/DeviceFormPage.vue'), props: (r) => ({ id: Number(r.params.id) }) },
        { path: 'networks', component: () => import('./pages/NetworksPage.vue') },
        { path: 'discovered', component: () => import('./pages/DiscoveredPage.vue') },
        { path: 'renewals', component: () => import('./pages/RenewalsPage.vue') },
        { path: 'scan', component: () => import('./pages/ScanPage.vue') },
        { path: 'services', component: () => import('./pages/ServicesPage.vue') },
        { path: 'services/:id(\\d+)', component: () => import('./pages/ServiceDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }) },
        { path: 'nginx-sites', component: () => import('./pages/NginxSitesPage.vue') },
        { path: 'nginx-sites/:id(\\d+)', component: () => import('./pages/NginxSiteDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }) },
        { path: 'tunnels', component: () => import('./pages/TunnelsPage.vue') },
        { path: 'tunnels/:id(\\d+)', component: () => import('./pages/TunnelDetailPage.vue'), props: (r) => ({ id: Number(r.params.id) }) },
        { path: 'ip-overview', component: () => import('./pages/IpOverviewPage.vue') },
        { path: 'graphs/:kind?', component: () => import('./pages/GraphsPage.vue'), props: (r) => ({ kind: (r.params.kind as string) || 'hosts' }) },
        { path: 'notifications', component: () => import('./pages/NotificationsPage.vue') },
        { path: 'device-types', component: () => import('./pages/DeviceTypesPage.vue') },
        { path: 'import', component: () => import('./pages/ImportPage.vue') },
        { path: 'export', component: () => import('./pages/ExportPage.vue') },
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
