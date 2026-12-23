import type {
  ChaptersResponse,
  MeResponse,
  OpenLessonRequest,
  OpenLessonResponse,
  Snapshot,
  StudentAction,
  TurnEvent,
} from './contract'

export interface TurnHandlers {
  onEvent: (event: TurnEvent) => void
  /** Abort signal: aborting stops reading the stream (server-side turn is not cancelled). */
  signal?: AbortSignal
}

/** Narrow transport seam (live HTTP/SSE or scripted mock). */
export interface LessonTransport {
  readonly mode: 'live' | 'mock'
  getMe(): Promise<MeResponse>
  getChapters(): Promise<ChaptersResponse>
  devLogin(): Promise<MeResponse>
  logout(): Promise<void>
  openLesson(request: OpenLessonRequest): Promise<OpenLessonResponse>
  regrade(lessonId: string, submissionId: string): Promise<Snapshot>
  getState(lessonId: string): Promise<Snapshot>
  sendTurn(lessonId: string, action: StudentAction, handlers: TurnHandlers): Promise<void>
}

type TransportMode = 'live' | 'mock'

export function resolveTransportMode(): TransportMode {
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search)
    if (params.get('mock') === '1') return 'mock'
    if (params.get('mock') === '0') return 'live'
  }
  const envMode = String(import.meta.env.VITE_API_MODE ?? '').trim().toLowerCase()
  if (envMode === 'mock') return 'mock'
  return 'live'
}
