import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { setUnauthorizedHandler } from './api/client'
import { useAuth } from './stores/auth'
import './styles.css'

const auth = useAuth()

setUnauthorizedHandler(() => {
  const current = router.currentRoute.value
  auth.clearSession()
  if (current.meta.requiresAuth) {
    void router.replace({
      name: 'login',
      query: { next: current.fullPath, reason: 'expired' },
    })
  }
})

void auth.bootstrap()

createApp(App).use(router).mount('#app')
