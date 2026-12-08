<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { messageOf, requestIdOf } from '../utils/errors'
import ErrorNotice from '../components/ErrorNotice.vue'

const auth = useAuth()
const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const error = ref<unknown>(null)

const submitting = computed(() => auth.state.submitting)
const sessionExpired = computed(() => route.query.reason === 'expired')
const loggedOut = computed(() => route.query.loggedOut === '1')

function safeNextTarget(): string {
  const raw = route.query.next
  if (typeof raw !== 'string') return '/courses'
  if (!raw.startsWith('/') || raw.startsWith('//')) return '/courses'
  if (raw === '/login') return '/courses'
  return raw
}

async function handleSubmit(): Promise<void> {
  if (submitting.value) return
  const account = username.value.trim()
  if (!account || !password.value) {
    error.value = new Error('请输入用户名和密码。')
    return
  }
  error.value = null
  try {
    await auth.login(account, password.value)
    await router.replace(safeNextTarget())
  } catch (caught) {
    error.value = caught
    password.value = ''
  }
}
</script>

<template>
  <section class="login-page" aria-labelledby="login-title">
    <aside class="login-aside">
      <p class="eyebrow">课程资料混合检索与证据溯源</p>
      <h1>让每个回答都能回到原文</h1>
      <p class="login-lead">
        面向课程资料的证据约束问答：回答必须引用可核验的 PDF 页面，检索与生成过程可追溯，权限与审计边界清晰。
      </p>
      <ul class="login-features">
        <li>
          <strong>可溯源引用</strong>
          <span>每条回答标注 E1… 证据，可跳转到原 PDF 对应页。</span>
        </li>
        <li>
          <strong>课程内权限</strong>
          <span>学生只读已发布资料；教师管理资料、索引与反馈。</span>
        </li>
        <li>
          <strong>过程留痕</strong>
          <span>资料、索引与账号操作写入课程审计记录。</span>
        </li>
      </ul>
      <p class="login-footnote">
        毕业设计原型 · 开发环境使用开发替身模型与开发替身嵌入，仅用于流程演示。
      </p>
    </aside>

    <div class="login-card card">
      <div class="login-card-head">
        <p class="eyebrow">账号登录</p>
        <h2 id="login-title">进入课程工作台</h2>
        <p class="description">使用管理员或课程成员账号登录。会话保存在 HttpOnly Cookie 中。</p>
      </div>

      <p v-if="sessionExpired" class="notice notice-warning" role="status">
        登录状态已过期，请重新登录后继续。
      </p>
      <p v-else-if="loggedOut" class="notice notice-success" role="status">
        已安全退出登录。
      </p>

      <ErrorNotice
        v-if="error"
        :message="messageOf(error)"
        :request-id="requestIdOf(error)"
        :retryable="false"
      />

      <form class="login-form" novalidate @submit.prevent="handleSubmit">
        <div class="field">
          <label class="field-label" for="login-username">用户名</label>
          <input
            id="login-username"
            v-model="username"
            class="input"
            type="text"
            name="username"
            autocomplete="username"
            maxlength="64"
            required
            :disabled="submitting"
          />
        </div>

        <div class="field">
          <label class="field-label" for="login-password">密码</label>
          <input
            id="login-password"
            v-model="password"
            class="input"
            type="password"
            name="password"
            autocomplete="current-password"
            maxlength="256"
            required
            :disabled="submitting"
          />
        </div>

        <button class="btn btn-primary btn-block" type="submit" :disabled="submitting">
          {{ submitting ? '正在登录…' : '登录' }}
        </button>
      </form>

      <p class="login-security-note">
        出于安全考虑，登录失败不会提示账号是否存在；连续失败会触发临时锁定。
      </p>

      <div class="login-links">
        <RouterLink to="/status">查看系统状态</RouterLink>
        <span aria-hidden="true">·</span>
        <span>仅限授权课程成员使用</span>
      </div>
    </div>
  </section>
</template>
