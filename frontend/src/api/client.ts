/**
 * 统一的同源 HTTP 客户端。
 *
 * - 会话令牌只存在于 HttpOnly Cookie，前端从不读写浏览器存储。
 * - CSRF 令牌只保存在内存中的 reactive 单例里，所有写请求自动携带。
 * - 错误统一为 ApiError，携带后端 {code, message, request_id}。
 */

import { reactive } from 'vue'

export const csrfState = reactive<{ token: string | null }>({ token: null })

export function setCsrfToken(token: string | null): void {
  csrfState.token = token
}

export type ApiMethod = 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'

export interface ApiOptions {
  method?: ApiMethod
  /** JSON 请求体；设置后自动序列化并附加 Content-Type。 */
  body?: unknown
  /** multipart/form-data 等原始请求体；不要与 body 同时使用。 */
  rawBody?: BodyInit | null
  headers?: Record<string, string>
  signal?: AbortSignal
  /** 写请求携带 X-CSRF-Token（默认 true，仅登录请求显式关闭）。 */
  csrf?: boolean
  /** 401 时不触发全局登出事件（启动引导 / 登录请求使用）。 */
  skipAuthRedirect?: boolean
  /** 问答等幂等写请求使用。 */
  idempotencyKey?: string
}

interface ErrorBody {
  code?: string
  message?: string
  request_id?: string | null
}

const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly requestId: string | null

  constructor(
    message: string,
    options: { code?: string; status?: number; requestId?: string | null } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = options.code ?? 'UNKNOWN_ERROR'
    this.status = options.status ?? 0
    this.requestId = options.requestId ?? null
  }
}

let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

function fallbackMessage(status: number): string {
  if (status === 401) return '未登录或会话已过期，请重新登录。'
  if (status === 403) return '当前账号没有执行此操作的权限。'
  if (status === 404) return '请求的内容不存在或无权访问。'
  if (status === 409) return '当前数据状态已变化，请刷新后重试。'
  if (status === 413) return '上传文件超过大小限制。'
  if (status === 422) return '请求内容不合法，请检查后重试。'
  if (status === 429) return '操作过于频繁，请稍后再试。'
  if (status >= 500) return '服务暂时无法完成请求，请稍后重试。'
  return '请求无法完成，请稍后重试。'
}

async function request<T>(url: string, options: ApiOptions): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(options.headers ?? {}),
  }

  const isWrite = method !== 'GET'
  if (isWrite && options.csrf !== false && csrfState.token) {
    headers['X-CSRF-Token'] = csrfState.token
  }
  if (options.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey
  }

  let body: BodyInit | undefined
  if (options.rawBody !== undefined && options.rawBody !== null) {
    body = options.rawBody
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers,
      body,
      credentials: 'include',
      signal: options.signal,
      cache: method === 'GET' ? 'no-cache' : 'default',
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求已取消。', { code: 'ABORTED' })
    }
    throw new ApiError('无法连接服务器，请确认后端服务已启动后重试。', {
      code: 'NETWORK_ERROR',
    })
  }

  const requestId = response.headers.get('X-Request-ID')
  const text = await response.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text) as unknown
    } catch {
      data = text
    }
  }

  if (!response.ok) {
    const errorBody =
      data !== null && typeof data === 'object' ? (data as ErrorBody) : null
    const apiError = new ApiError(errorBody?.message || fallbackMessage(response.status), {
      code: errorBody?.code || `HTTP_${response.status}`,
      status: response.status,
      requestId: errorBody?.request_id ?? requestId,
    })
    if (response.status === 401 && !options.skipAuthRedirect) {
      unauthorizedHandler?.()
    }
    throw apiError
  }

  return (data === null ? undefined : data) as T
}

/** 访问 `/api/v1` 下的业务接口。 */
export function apiFetch<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const normalized = path.startsWith('/') ? path : `/${path}`
  return request<T>(`${API_BASE}${normalized}`, options)
}
