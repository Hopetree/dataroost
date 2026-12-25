import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { createPinia } from 'pinia'
import { createApp } from 'vue'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './styles/main.css'
import { ApiError, setCsrfProvider, setUnauthorizedHandler } from './api/http'
import App from './App.vue'
import router from './router'
import { useBrandingStore } from './stores/branding'
import { useSessionStore } from './stores/session'
import { useUiStore } from './stores/ui'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => {
        if (error instanceof ApiError) {
          if (error.status >= 400 && error.status < 500) return false
          if (error.status === 503) return false
        }
        return failureCount < 1
      },
    },
  },
})
app.use(VueQueryPlugin, { queryClient })
app.use(ElementPlus, { locale: zhCn })

setCsrfProvider(() => useSessionStore().csrfToken)
setUnauthorizedHandler(() => {
  const session = useSessionStore()
  session.clearSession()
  const current = router.currentRoute.value
  if (current.name !== 'login') {
    router.replace({ name: 'login', query: { redirect: current.fullPath } })
  }
})

useUiStore(pinia).applyTheme()

const branding = useBrandingStore(pinia)
void branding.load().finally(() => {
  app.use(router)
  app.mount('#app')
})
