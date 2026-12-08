<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
import AppTopBar from './components/AppTopBar.vue'
import { useAuth } from './stores/auth'

const auth = useAuth()
</script>

<template>
  <div class="app-shell">
    <AppTopBar />

    <main class="app-main">
      <RouterView v-if="auth.state.initialized" />
      <div v-else class="app-boot" role="status" aria-live="polite">
        <span class="spinner" aria-hidden="true"></span>
        <p>正在检查登录状态…</p>
      </div>
    </main>

    <footer class="app-footer">
      <p>课程资料混合检索与证据溯源问答系统 · 毕业设计原型</p>
      <p class="footer-meta">
        <RouterLink to="/status">系统状态</RouterLink>
        <span aria-hidden="true">·</span>
        <span>接口基址 <code>/api/v1</code></span>
      </p>
    </footer>
  </div>
</template>
