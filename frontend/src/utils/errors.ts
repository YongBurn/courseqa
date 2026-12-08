/** 将未知异常收敛为可展示的中文消息，绝不展示堆栈。 */

import { ApiError } from '../api/client'

export function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return '操作失败，请稍后重试。'
}

export function requestIdOf(error: unknown): string | null {
  return error instanceof ApiError ? error.requestId : null
}

export function codeOf(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null
}

export function statusOf(error: unknown): number | null {
  return error instanceof ApiError ? error.status : null
}
