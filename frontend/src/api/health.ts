/**
 * 健康检查端点位于 `/health/*`（不在 `/api/v1` 前缀下）。
 * 探针不抛出异常：网络不可达也作为可展示的状态返回。
 */

export interface HealthProbeResult {
  reachable: boolean
  ok: boolean
  status: number | null
  payload: { status?: string } | null
}

export async function probeHealth(
  path: '/health/live' | '/health/ready',
): Promise<HealthProbeResult> {
  try {
    const response = await fetch(path, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      credentials: 'include',
      cache: 'no-cache',
    })
    let payload: { status?: string } | null = null
    try {
      const parsed = (await response.json()) as unknown
      if (parsed !== null && typeof parsed === 'object') {
        payload = parsed as { status?: string }
      }
    } catch {
      payload = null
    }
    return { reachable: true, ok: response.ok, status: response.status, payload }
  } catch {
    return { reachable: false, ok: false, status: null, payload: null }
  }
}
