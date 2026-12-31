import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useBrandingStore } from '@/stores/branding'
import { useSessionStore } from '@/stores/session'

declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    public?: boolean
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/',
    component: () => import('@/layouts/AdminLayout.vue'),
    children: [
      {
        path: '',
        name: 'overview',
        component: () => import('@/views/OverviewView.vue'),
        meta: { title: '概览' },
      },
      {
        path: 'apps',
        name: 'apps',
        component: () => import('@/views/HostedAppsView.vue'),
        meta: { title: '托管应用' },
      },
      {
        path: 'collections',
        name: 'collections',
        component: () => import('@/views/CollectionsView.vue'),
        meta: { title: '集合管理' },
      },
      {
        path: 'collections/:name/records',
        name: 'records',
        component: () => import('@/views/RecordsView.vue'),
        meta: { title: '记录列表' },
      },
      {
        path: 'collections/:name/records/:id',
        name: 'record-detail',
        component: () => import('@/views/RecordDetailView.vue'),
        meta: { title: '记录详情' },
      },
      {
        path: 'collections/:name/records/:id/versions',
        name: 'record-versions',
        component: () => import('@/views/RecordVersionsView.vue'),
        meta: { title: '版本历史' },
      },
      {
        path: 'audit',
        name: 'audit',
        component: () => import('@/views/AuditView.vue'),
        meta: { title: '审计日志' },
      },
      {
        path: 'ai',
        name: 'ai',
        component: () => import('@/views/AiManageView.vue'),
        meta: { title: 'AI 管理' },
      },
      {
        path: 'clients',
        name: 'clients',
        component: () => import('@/views/ClientsView.vue'),
        meta: { title: '客户端' },
      },
      {
        path: 'backups',
        name: 'backups',
        component: () => import('@/views/BackupsView.vue'),
        meta: { title: '备份' },
      },
      {
        path: 'settings',
        name: 'settings',
        component: () => import('@/views/SettingsView.vue'),
        meta: { title: '设置' },
      },
      {
        path: ':pathMatch(.*)*',
        name: 'not-found',
        component: () => import('@/views/NotFoundView.vue'),
        meta: { title: '页面不存在' },
      },
    ],
  },
]

export const router = createRouter({
  history: createWebHistory('/admin/'),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  if (!session.loaded) {
    await session.fetchSession()
  }
  if (to.name === 'login') {
    if (session.authenticated) return { name: 'overview' }
    return true
  }
  if (!session.authenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  return true
})

router.afterEach((to) => {
  const branding = useBrandingStore()
  const title = to.meta.title ? `${to.meta.title} · ${branding.name}` : `${branding.name} 管理台`
  document.title = title
})

export default router
