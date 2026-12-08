/**
 * 当前登录用户与内存 CSRF 令牌的唯一状态源。
 * 浏览器存储中不保存任何认证信息。
 */

import { computed, reactive } from 'vue'
import { ApiError, apiFetch, setCsrfToken } from '../api/client'
import type { AuthResponse, User } from '../api/types'

interface AuthState {
  user: User | null
  /** 启动时 /auth/me 引导是否完成 */
  initialized: boolean
  /** 引导请求进行中 */
  loading: boolean
  /** 登录表单提交中 */
  submitting: boolean
}

const state = reactive<AuthState>({
  user: null,
  initialized: false,
  loading: false,
  submitting: false,
})

let bootstrapPromise: Promise<void> | null = null

async function bootstrap(): Promise<void> {
  if (state.initialized) return
  if (bootstrapPromise) return bootstrapPromise

  state.loading = true
  bootstrapPromise = (async () => {
    try {
      const data = await apiFetch<AuthResponse>('/auth/me', { skipAuthRedirect: true })
      state.user = data.user
      setCsrfToken(data.csrf_token)
    } catch (error) {
      state.user = null
      setCsrfToken(null)
      // 未登录（401）是正常状态；网络不可用时保持未登录，由页面展示连接错误。
      if (!(error instanceof ApiError) || error.status !== 401) {
        // 引导失败不阻塞界面，后续操作会给出具体错误。
      }
    } finally {
      state.loading = false
      state.initialized = true
      bootstrapPromise = null
    }
  })()

  return bootstrapPromise
}

async function login(username: string, password: string): Promise<User> {
  state.submitting = true
  try {
    const data = await apiFetch<AuthResponse>('/auth/login', {
      method: 'POST',
      body: { username, password },
      csrf: false,
      skipAuthRedirect: true,
    })
    state.user = data.user
    state.initialized = true
    setCsrfToken(data.csrf_token)
    return data.user
  } finally {
    state.submitting = false
  }
}

async function logout(): Promise<void> {
  try {
    await apiFetch<{ status: string }>('/auth/logout', { method: 'POST' })
  } catch (error) {
    // 会话已失效时也应清理本地状态；其他错误（如 CSRF）交给调用方提示。
    if (!(error instanceof ApiError) || error.status !== 401) {
      throw error
    }
  }
  clearSession()
}

function clearSession(): void {
  state.user = null
  setCsrfToken(null)
}

const isAuthenticated = computed(() => state.user !== null)

export function useAuth() {
  return {
    state,
    isAuthenticated,
    bootstrap,
    login,
    logout,
    clearSession,
  }
}
