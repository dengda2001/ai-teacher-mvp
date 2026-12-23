import type {
  ChaptersResponse,
  MeResponse,
  OpenLessonRequest,
  OpenLessonResponse,
  Snapshot,
  StudentAction,
  TraceResponse,
  TurnEvent,
} from './contract'
import {
  ApiError,
  fromUnknownError,
  isAbortError,
  isApiError,
  parseErrorResponse,
  requestJson,
} from './http'
import { consumeSse } from './sse'
import type { LessonTransport, TurnHandlers } from './transport'

/** Optional dev-only debug endpoint (`GET /api/trace?n=50`). Not used by the student UI. */
export function createTraceClient(baseUrl = '') {
  const base = baseUrl.replace(/\/+$/, '')
  return {
    getTrace(n = 50): Promise<TraceResponse> {
      return requestJson<TraceResponse>(`/api/trace?n=${encodeURIComponent(String(n))}`, {
        baseUrl: base,
      })
    },
  }
}

/** Live transport: same-origin BFF endpoints with fetch + SSE. */
export function createLiveTransport(baseUrl = ''): LessonTransport {
  const base = baseUrl.replace(/\/+$/, '')

  const json = <T>(path: string, init?: RequestInit): Promise<T> =>
    requestJson<T>(path, { ...init, baseUrl: base })

  return {
    mode: 'live',

    getMe(): Promise<MeResponse> {
      return json<MeResponse>('/api/me')
    },

    getChapters() {
      return json<ChaptersResponse>('/api/chapters')
    },

    devLogin(): Promise<MeResponse> {
      return json<MeResponse>('/api/auth/dev-login', {
        method: 'POST',
        body: JSON.stringify({}),
      })
    },

    async logout(): Promise<void> {
      await json<void>('/api/auth/logout', { method: 'POST' })
    },

    openLesson(request: OpenLessonRequest): Promise<OpenLessonResponse> {
      return json<OpenLessonResponse>('/api/lessons', {
        method: 'POST',
        body: JSON.stringify(request),
      })
    },

    regrade(lessonId: string, submissionId: string): Promise<Snapshot> {
      return json<Snapshot>(`/api/lessons/${encodeURIComponent(lessonId)}/regrade`, {
        method: 'POST',
        body: JSON.stringify({ submission_id: submissionId }),
      })
    },

    getState(lessonId: string): Promise<Snapshot> {
      return json<Snapshot>(`/api/lessons/${encodeURIComponent(lessonId)}/state`)
    },

    async sendTurn(lessonId: string, action: StudentAction, handlers: TurnHandlers): Promise<void> {
      const url = `${base}/api/lessons/${encodeURIComponent(lessonId)}/turn`
      let res: Response
      try {
        res = await fetch(url, {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'text/event-stream',
          },
          body: JSON.stringify({ action }),
          signal: handlers.signal,
        })
      } catch (error) {
        throw fromUnknownError(error)
      }

      if (!res.ok) {
        throw await parseErrorResponse(res)
      }

      const contentType = (res.headers.get('content-type') ?? '').toLowerCase()
      if (contentType.includes('application/json')) {
        // Defensive: some proxies may turn an envelope into a 200 JSON response.
        const text = await res.text()
        let data: unknown = null
        try {
          data = text ? JSON.parse(text) : null
        } catch {
          data = null
        }
        if (data && typeof data === 'object' && 'error' in data) {
          const err = (data as { error?: { message?: string; code?: string } }).error
          throw new ApiError({
            code: err?.code ?? 'invalid_response',
            message: err?.message ?? '服务返回了异常响应。',
            retryable: true,
            status: res.status,
          })
        }
        if (data && typeof data === 'object' && typeof (data as { type?: unknown }).type === 'string') {
          handlers.onEvent(data as TurnEvent)
          return
        }
        throw new ApiError({
          code: 'invalid_response',
          message: '服务返回了无法解析的响应。',
          retryable: true,
          status: res.status,
        })
      }

      if (!res.body) {
        throw new ApiError({
          code: 'network_error',
          message: '连接中断，未收到响应流。',
          retryable: true,
        })
      }

      let completed = false
      try {
        await consumeSse(
          res.body,
          (message) => {
            if (!message.data) return
            let parsed: unknown
            try {
              parsed = JSON.parse(message.data)
            } catch {
              // Ignore malformed frames; turn_completed remains authoritative.
              return
            }
            if (!parsed || typeof parsed !== 'object') return
            const event = parsed as Partial<TurnEvent>
            if (typeof event.type !== 'string') return
            if (event.type === 'turn_completed') completed = true
            handlers.onEvent(parsed as TurnEvent)
          },
          handlers.signal,
        )
      } catch (error) {
        if (isAbortError(error)) throw error
        if (isApiError(error)) throw error
        throw fromUnknownError(error)
      }

      if (!completed && !handlers.signal?.aborted) {
        throw new ApiError({
          code: 'stream_interrupted',
          message: '连接中断，正在恢复…',
          retryable: true,
        })
      }
    },
  }
}
