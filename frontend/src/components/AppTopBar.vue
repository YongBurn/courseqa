<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import StatusBadge from './StatusBadge.vue'
import { useAuth } from '../stores/auth'
import { messageOf } from '../utils/errors'
import { userRoleLabel, userRoleTone } from '../utils/labels'

const auth = useAuth()
const router = useRouter()

const loggingOut = ref(false)
const logoutError = ref('')

const brandTarget = computed(() => (auth.state.user ? '/courses' : '/status'))
const isAdmin = computed(() => auth.state.user?.role === 'admin')

async function handleLogout(): Promise<void> {
  if (loggingOut.value) return
  loggingOut.value = true
  logoutError.value = ''
  try {
    await auth.logout()
    await router.replace({ name: 'login', query: { loggedOut: '1' } })
  } catch (error) {
    logoutError.value = messageOf(error)
  } finally {
    loggingOut.value = false
  }
}
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <RouterLink class="brand" :to="brandTarget" aria-label="课程资料问答系统首页">
        <span class="brand-mark" aria-hidden="true">课</span>
        <span class="brand-text">课程资料问答系统</span>
      </RouterLink>

      <nav class="topbar-nav" aria-label="主导航">
        <RouterLink v-if="auth.state.user" class="nav-link" to="/courses">我的课程</RouterLink>
        <RouterLink v-if="isAdmin" class="nav-link" to="/admin">账号与课程管理</RouterLink>
        <RouterLink class="nav-link" to="/status">系统状态</RouterLink>
      </nav>

      <div v-if="auth.state.user" class="topbar-account">
        <span class="user-chip">
          <span class="user-name">{{ auth.state.user.display_name }}</span>
          <span class="user-account">@{{ auth.state.user.username }}</span>
        </span>
        <StatusBadge
          :label="userRoleLabel(auth.state.user.role)"
          :tone="userRoleTone(auth.state.user.role)"
          :dot="false"
        />
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          :disabled="loggingOut"
          @click="handleLogout"
        >
          {{ loggingOut ? '退出中…' : '退出登录' }}
        </button>
      </div>
      <div v-else class="topbar-account">
        <RouterLink class="btn btn-primary btn-sm" to="/login">登录</RouterLink>
      </div>
    </div>

    <p v-if="logoutError" class="topbar-message" role="alert">{{ logoutError }}</p>
  </header>
</template>
