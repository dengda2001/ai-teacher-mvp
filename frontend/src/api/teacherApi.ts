import type {
  AiGenerationPreview,
  TeacherAuditQueue,
  TeacherChapterContent,
  TeacherChapterListResponse,
  TeacherChapterSource,
  TeacherItemDetail,
  TeacherItemHistoryResponse,
  TeacherReport,
  TeacherReviewRequest,
  TeacherReviewResponse,
  TeacherRoster,
  TeacherStudentsResponse,
} from './contract'
import {
  DemoRequestError,
  demoAiPreview,
  demoAuditQueue,
  demoChapterContent,
  demoChapterSource,
  demoContentChapters,
  demoItemDetail,
  demoItemHistory,
  demoReport,
  demoReview,
  demoRoster,
  demoStudentsOverview,
} from './teacherDemo'

export class TeacherApiError extends Error {
  status: number
  code: string
  details?: Record<string, unknown>

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

export interface TeacherApi {
  getRoster(signal?: AbortSignal): Promise<TeacherRoster>
  getStudents(signal?: AbortSignal): Promise<TeacherStudentsResponse>
  getReport(studentId: string, chapterId: string, signal?: AbortSignal): Promise<TeacherReport>
  getContentChapters(signal?: AbortSignal): Promise<TeacherChapterListResponse>
  getChapter(code: string, signal?: AbortSignal): Promise<TeacherChapterContent>
  getItem(id: string, signal?: AbortSignal): Promise<TeacherItemDetail>
  getChapterSource(code: string, signal?: AbortSignal): Promise<TeacherChapterSource>
  getAuditQueue(chapterCode?: string | null, signal?: AbortSignal): Promise<TeacherAuditQueue>
  reviewItem(id: string, body: TeacherReviewRequest, signal?: AbortSignal): Promise<TeacherReviewResponse>
  getHistory(id: string, signal?: AbortSignal): Promise<TeacherItemHistoryResponse>
  getAiPreview(): AiGenerationPreview
}

export function makeRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`
}

function fromDemoError(error: unknown): never {
  if (error instanceof DemoRequestError) {
    throw new TeacherApiError(error.status, error.code, error.message, error.details)
  }
  if (error instanceof TeacherApiError) throw error
  throw new TeacherApiError(0, 'network', error instanceof Error ? error.message : '读取失败，请稍后重试。')
}

function mockApi(): TeacherApi {
  const call = <T>(fn: () => T): Promise<T> => {
    try {
      return Promise.resolve(fn())
    } catch (error) {
      try {
        fromDemoError(error)
      } catch (wrapped) {
        return Promise.reject(wrapped)
      }
    }
  }
  return {
    getRoster: () => call(() => demoRoster),
    getStudents: () => call(() => demoStudentsOverview()),
    getReport: (studentId, chapterId) => call(() => demoReport(studentId, chapterId)),
    getContentChapters: () => call(() => demoContentChapters()),
    getChapter: code => call(() => demoChapterContent(code)),
    getItem: id => call(() => demoItemDetail(id)),
    getChapterSource: code => call(() => demoChapterSource(code)),
    getAuditQueue: chapterCode => call(() => demoAuditQueue(chapterCode)),
    reviewItem: (id, body) => call(() => demoReview(id, body)),
    getHistory: id => call(() => demoItemHistory(id)),
    getAiPreview: () => demoAiPreview,
  }
}

export function createTeacherApi(token: string, demo: boolean): TeacherApi {
  if (demo) return mockApi()

  async function request<T>(
    path: string,
    options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
  ): Promise<T> {
    let response: Response
    try {
      response = await fetch('/api/teacher/' + path, {
        method: options.method ?? 'GET',
        signal: options.signal,
        credentials: 'omit',
        cache: 'no-store',
        redirect: 'error',
        headers: {
          Authorization: 'Bearer ' + token,
          ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      })
    } catch (error) {
      if (options.signal?.aborted) throw error
      throw new TeacherApiError(0, 'network', '网络请求失败，请检查连接后重试。')
    }
    let data: unknown = null
    try {
      data = await response.json()
    } catch {
      data = null
    }
    if (!response.ok) {
      const envelope = data as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | null
      const err = envelope?.error
      throw new TeacherApiError(
        response.status,
        err?.code ?? 'request_failed',
        err?.message ?? (response.status === 401 || response.status === 403
          ? '无权访问教师数据。' : '请求失败，请稍后重试。'),
        err?.details,
      )
    }
    return data as T
  }

  return {
    getRoster: signal => request<TeacherRoster>('roster', { signal }),
    getStudents: signal => request<TeacherStudentsResponse>('students', { signal }),
    getReport: (studentId, chapterId, signal) => request<TeacherReport>(
      `students/${encodeURIComponent(studentId)}/report?chapter_id=${encodeURIComponent(chapterId)}`,
      { signal },
    ),
    getContentChapters: signal => request<TeacherChapterListResponse>('content/chapters', { signal }),
    getChapter: (code, signal) => request<TeacherChapterContent>(
      `content/chapters/${encodeURIComponent(code)}`, { signal },
    ),
    getItem: (id, signal) => request<TeacherItemDetail>(
      `content/items/${encodeURIComponent(id)}`, { signal },
    ),
    getChapterSource: (code, signal) => request<TeacherChapterSource>(
      `content/chapters/${encodeURIComponent(code)}/source`, { signal },
    ),
    getAuditQueue: (chapterCode, signal) => request<TeacherAuditQueue>(
      chapterCode ? `audit/queue?chapter_code=${encodeURIComponent(chapterCode)}` : 'audit/queue',
      { signal },
    ),
    reviewItem: (id, body, signal) => request<TeacherReviewResponse>(
      `audit/items/${encodeURIComponent(id)}/review`,
      { method: 'POST', body, signal },
    ),
    getHistory: (id, signal) => request<TeacherItemHistoryResponse>(
      `audit/items/${encodeURIComponent(id)}/history`, { signal },
    ),
    getAiPreview: () => demoAiPreview,
  }
}
