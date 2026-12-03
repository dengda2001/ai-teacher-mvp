import type { Action, AppState, SessionResp, StepEvent, Visual } from './types'

// 开发期走 Vite 代理（同源 /api）；生产可用 VITE_API_BASE 指定后端地址。
const BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, init)
  const text = await res.text()
  let data: unknown
  try {
    data = text ? JSON.parse(text) : {}
  } catch {
    data = { raw: text }
  }
  if (!res.ok) {
    const msg = (data as { error?: string })?.error ?? `HTTP ${res.status}`
    throw new Error(msg)
  }
  return data as T
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export const api = {
  session: () => req<SessionResp>('/api/session', { method: 'POST' }),
  reset: () => req<SessionResp>('/api/reset', { method: 'POST' }),
  state: (sid: string) => req<AppState>(`/api/state?sid=${encodeURIComponent(sid)}`),
  step: (sid: string, event: StepEvent) =>
    req<Action>('/api/step', {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify({ sid, event }),
    }),
  trace: (n = 40) => req<Array<Record<string, unknown>>>(`/api/trace?n=${n}`),
  visuals: (kpId: string) => req<Visual[]>(`/api/visuals?kp_id=${encodeURIComponent(kpId)}`),
}
