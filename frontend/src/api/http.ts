import type { ApiError as ApiErrorShape, ErrorResponse, Snapshot } from './contract'

/** Error thrown by the HTTP / SSE transport. Mirrors the contract `ApiError` envelope. */
export class ApiError extends Error {
  code: string
  retryable: boolean
  status?: number
  retryAfterMs?: number
  details?: Record<string, unknown>
  snapshot?: Snapshot

  constructor(init: {
    code: string
    message: string
    retryable?: boolean
    status?: number
    retryAfterMs?: number
    details?: Record<string, unknown>
    snapshot?: Snapshot
  }) {
    super(init.message || init.code)
    this.name = 'ApiError'
    this.code = init.code
    this.retryable = init.retryable ?? false
    this.status = init.status
    this.retryAfterMs = init.retryAfterMs
    this.details = init.details
    this.snapshot = init.snapshot
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

export function abortError(): DOMException {
  return new DOMException('The operation was aborted.', 'AbortError')
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  )
}

export function fromUnknownError(error: unknown): ApiError {
  if (isApiError(error)) return error
  if (isAbortError(error)) {
    return new ApiError({ code: 'aborted', message: '请求已取消。', retryable: false })
  }
  return new ApiError({
    code: 'network_error',
    message: '网络连接中断，请检查网络后重试。',
    retryable: true,
  })
}

function fallbackMessage(status: number, code: string): string {
  switch (code) {
    case 'unauthorized':
      return '登录已失效，请重新登录。'
    case 'forbidden':
      return '没有权限访问该内容。'
    case 'lesson_not_found':
      return '未找到该课次，请返回开课页重新开始。'
    case 'insufficient_credit':
      return '课时余额不足，请联系管理员充值。'
    case 'chapter_complete':
      return '本章已完成，无需再开新节。'
    case 'chapter_not_available':
      return '当前章节暂不可开课。'
    case 'version_conflict':
      return '页面不是最新状态，已为你刷新。'
    case 'turn_in_progress':
      return '老师正在讲解，请稍候。'
    case 'rate_limited':
      return '操作太频繁，请稍后再试。'
    default:
      if (status === 401) return '登录已失效，请重新登录。'
      if (status === 403) return '没有权限访问该内容。'
      if (status === 404) return '未找到请求的内容。'
      if (status >= 500) return '服务暂时不可用，请稍后重试。'
      return `请求失败（HTTP ${status}）`
  }
}

function fallbackCode(status: number): string {
  switch (status) {
    case 401:
      return 'unauthorized'
    case 403:
      return 'forbidden'
    case 404:
      return 'lesson_not_found'
    case 429:
      return 'rate_limited'
    default:
      return status >= 500 ? 'internal_error' : 'http_error'
  }
}

export function apiErrorFromEnvelope(body: unknown, status: number): ApiError {
  const envelope = body && typeof body === 'object' ? (body as Partial<ErrorResponse>) : null
  const raw = envelope?.error as Partial<ApiErrorShape> | undefined
  const code = typeof raw?.code === 'string' && raw.code ? raw.code : fallbackCode(status)
  const message =
    typeof raw?.message === 'string' && raw.message ? raw.message : fallbackMessage(status, code)
  const retryable =
    typeof raw?.retryable === 'boolean' ? raw.retryable : status >= 500 || status === 429
  return new ApiError({
    code,
    message,
    retryable,
    status,
    retryAfterMs: typeof raw?.retry_after_ms === 'number' ? raw.retry_after_ms : undefined,
    details: raw?.details,
    snapshot: envelope?.snapshot,
  })
}

/** Parse a non-2xx fetch Response into an ApiError (using the `{error, snapshot?}` JSON envelope). */
export async function parseErrorResponse(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    const text = await res.text()
    if (text) body = JSON.parse(text)
  } catch {
    body = null
  }
  return apiErrorFromEnvelope(body, res.status)
}

export interface RequestJsonOptions extends RequestInit {
  baseUrl?: string
}

/** JSON request helper with cookie credentials, JSON headers, and error envelope parsing. */
export async function requestJson<T>(path: string, options: RequestJsonOptions = {}): Promise<T> {
  const { baseUrl = '', ...init } = options
  const headers = new Headers(init.headers)
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')

  let res: Response
  try {
    res = await fetch(`${baseUrl}${path}`, {
      ...init,
      headers,
      credentials: 'include',
    })
  } catch (error) {
    throw fromUnknownError(error)
  }

  if (!res.ok) {
    throw await parseErrorResponse(res)
  }

  if (res.status === 204) {
    return undefined as T
  }
  const text = await res.text()
  if (!text) return undefined as T
  try {
    return JSON.parse(text) as T
  } catch {
    throw new ApiError({
      code: 'invalid_response',
      message: '服务返回了无法解析的数据。',
      retryable: true,
      status: res.status,
    })
  }
}

/** HTTP status attached by the transport (not part of the wire `ApiError` shape). */
export function errorStatus(error: ApiErrorShape): number | undefined {
  return (error as ApiErrorShape & { status?: number }).status
}

/** Latest snapshot attached to 409 envelopes (version_conflict / chapter_complete). */
export function errorSnapshot(error: ApiErrorShape): Snapshot | undefined {
  return (error as ApiErrorShape & { snapshot?: Snapshot }).snapshot
}
