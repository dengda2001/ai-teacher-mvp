import { baseUrl, boardPreview } from '../api/baseUrl'
import { buildCheckStepDraft, buildStudentInput } from './studentInput'
import { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import type {
  ApiError,
  ChaptersResponse,
  MeResponse,
  OpenLessonRequest,
  Prompt,
  Snapshot,
  StudentAction,
} from '../api/contract'
import { createLiveTransport } from '../api/client'
import {
  ApiError as HttpApiError,
  errorSnapshot,
  errorStatus,
  fromUnknownError,
  isAbortError,
  isApiError,
} from '../api/http'
import { createMockTransport } from '../api/mockTransport'
import { resolveTransportMode } from '../api/transport'
import type { LessonTransport } from '../api/transport'
import { computeTiming, isLessonOverdueSnapshot } from './timing'
import type { Timing } from './timing'
import { initialLessonState, lessonReducer } from './lessonReducer'
import type { FormState, LessonState } from './lessonReducer'

const LESSON_KEY_PREFIX = boardPreview ? 'ait:board:lesson:' : 'ait:lesson:'
const START_ACTION_PREFIX = boardPreview ? 'ait:board:start-action:' : 'ait:start-action:'

function createTransport(): LessonTransport {
  if (resolveTransportMode() === 'mock') {
    return createMockTransport()
  }
  return createLiveTransport(baseUrl)
}

const transport: LessonTransport = createTransport()

function searchParams(): URLSearchParams {
  return typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : new URLSearchParams()
}

function readStoredLesson(studentId: string): string | null {
  try {
    return localStorage.getItem(`${LESSON_KEY_PREFIX}${studentId}`)
  } catch {
    return null
  }
}

function writeStoredLesson(studentId: string, lessonId: string): void {
  try {
    localStorage.setItem(`${LESSON_KEY_PREFIX}${studentId}`, lessonId)
  } catch {
    // ignore storage failures
  }
}

function removeStoredLesson(studentId: string | null | undefined): void {
  if (!studentId) return
  try {
    localStorage.removeItem(`${LESSON_KEY_PREFIX}${studentId}`)
  } catch {
    // ignore
  }
}

function clearAllStoredLessons(): void {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (key && key.startsWith(LESSON_KEY_PREFIX)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
    const startKeys: string[] = []
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const key = sessionStorage.key(i)
      if (key && key.startsWith(START_ACTION_PREFIX)) startKeys.push(key)
    }
    for (const key of startKeys) sessionStorage.removeItem(key)
  } catch {
    // ignore
  }
}

function readStartAction(lessonId: string): StudentAction | null {
  try {
    const raw = sessionStorage.getItem(`${START_ACTION_PREFIX}${lessonId}`)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<StudentAction>
    if (parsed && parsed.type === 'start' && typeof parsed.action_id === 'string' && typeof parsed.expected_version === 'number') {
      return parsed as StudentAction
    }
    return null
  } catch {
    return null
  }
}

function writeStartAction(lessonId: string, action: StudentAction): void {
  try {
    sessionStorage.setItem(`${START_ACTION_PREFIX}${lessonId}`, JSON.stringify(action))
  } catch {
    // ignore
  }
}

function clearStartAction(lessonId: string): void {
  try {
    sessionStorage.removeItem(`${START_ACTION_PREFIX}${lessonId}`)
  } catch {
    // ignore
  }
}

function newActionId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch {
    // fall through
  }
  return `act_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function hasQuestionAction(prompt: Prompt | null): boolean {
  if (!prompt || prompt.kind === 'summary') return false
  return Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === 'question')
}

function promptEqual(a: Prompt | null | undefined, b: Prompt | null | undefined): boolean {
  if (a === b) return true
  if (!a || !b) return false
  try {
    return JSON.stringify(a) === JSON.stringify(b)
  } catch {
    return false
  }
}



export interface LessonController {
  state: LessonState
  timing: Timing
  transportMode: 'live' | 'mock'
  loginDev: () => void
  logout: () => void
  retryBoot: () => void
  getChapters: () => Promise<ChaptersResponse>
  openLesson: (id: string, mode?: 'resume' | 'remedial', assignment?: OpenLessonRequest['assignment']) => void
  nextLesson: (mode?: 'resume' | 'remedial') => void
  regrade: (submissionId: string) => void
  performAction: (actionId: string) => void
  settleExpired: () => void
  sendAsk: () => void
  retryFailed: () => void
  refreshState: () => void
  setFieldValue: (key: string, value: string) => void
  setAskDraft: (draft: string) => void
  toggleAsk: () => void
  closeAsk: () => void
  returnToOpenScreen: () => void
}

export function useLessonController(): LessonController {
  const [state, dispatch] = useReducer(lessonReducer, undefined, initialLessonState)
  const stateRef = useRef(state)
  stateRef.current = state

  const [perfNow, setPerfNow] = useState(() => performance.now())
  const busyRef = useRef(false)
  const unmountedRef = useRef(false)
  const abortRef = useRef<AbortController | null>(null)
  const lastResyncRef = useRef(0)
  const bootRunRef = useRef(0)

  const timing = useMemo(
    () => computeTiming(state.snapshot, state.snapshotPerf, perfNow),
    [state.snapshot, state.snapshotPerf, perfNow],
  )

  useEffect(() => {
    const id = window.setInterval(() => setPerfNow(performance.now()), 250)
    return () => window.clearInterval(id)
  }, [])

  useEffect(() => {
    if (!state.toast) return
    const toastId = state.toast.id
    const timer = window.setTimeout(() => dispatch({ type: 'TOAST_CLEAR', id: toastId }), 2200)
    return () => window.clearTimeout(timer)
  }, [state.toast])

  useEffect(() => {
    unmountedRef.current = false
    return () => {
      unmountedRef.current = true
      abortRef.current?.abort()
    }
  }, [])

  function clearStoredLessonForCurrent(): void {
    removeStoredLesson(stateRef.current.me?.student_id)
  }

  function handleStateAccessError(error: ApiError, lessonId?: string): boolean {
    if (errorStatus(error) === 401 || error.code === 'unauthorized') {
      dispatch({ type: 'AUTH_REQUIRED' })
      return true
    }
    if (errorStatus(error) === 404 || error.code === 'lesson_not_found') {
      clearStoredLessonForCurrent()
      if (lessonId) clearStartAction(lessonId)
      dispatch({ type: 'OPEN_SCREEN', toast: '上次的课次已不存在，请重新开始。' })
      return true
    }
    if (errorStatus(error) === 403 || error.code === 'forbidden') {
      dispatch({ type: 'FORBIDDEN', message: error.message || '没有权限访问该课次。' })
      return true
    }
    return false
  }

  async function recoverAfterStreamFailure(lessonId: string, action: StudentAction): Promise<void> {
    dispatch({ type: 'RECOVERY_START', message: '连接中断，正在恢复…' })
    try {
      let snap = await transport.getState(lessonId)
      let polls = 0
      while (snap.in_progress_turn_id && polls < 30 && !unmountedRef.current) {
        dispatch({ type: 'RECOVERY_MESSAGE', message: '老师正在讲解，正在恢复进度…' })
        await sleep(1000)
        snap = await transport.getState(lessonId)
        polls += 1
      }
      if (unmountedRef.current) return
      const prev = stateRef.current.snapshot
      const versionChanged = snap.version !== (prev?.version ?? -1)
      const promptChanged = !promptEqual(snap.prompt, prev?.prompt ?? null)
      if (versionChanged || promptChanged) {
        dispatch({
          type: 'RECOVERY_DONE',
          snapshot: snap,
          perf: performance.now(),
          toast: '已恢复最新进度',
        })
        if (action.type === 'start' && snap.prompt !== null) clearStartAction(lessonId)
        if (snap.status === 'active' && snap.prompt === null && !snap.in_progress_turn_id && !isLessonOverdueSnapshot(snap)) {
          await ensureActive(lessonId, snap)
        }
        return
      }
      if (snap.in_progress_turn_id) {
        dispatch({
          type: 'TURN_HTTP_ERROR',
          action,
          error: new HttpApiError({
            code: 'turn_in_progress',
            message: '老师仍在处理，请稍后刷新状态或重试。',
            retryable: true,
            status: 409,
            retryAfterMs: 1000,
          }),
          perf: performance.now(),
        })
        return
      }
      dispatch({
        type: 'TURN_HTTP_ERROR',
        action,
        error: new HttpApiError({
          code: 'stream_interrupted',
          message: '连接中断，本次操作可能尚未完成。可以重试（沿用同一次提交）或刷新状态。',
          retryable: true,
        }),
        perf: performance.now(),
      })
    } catch (raw) {
      if (isAbortError(raw)) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (handleStateAccessError(error, lessonId)) return
      dispatch({
        type: 'TURN_HTTP_ERROR',
        action,
        error: isApiError(error)
          ? error
          : new HttpApiError({
              code: 'network_error',
              message: '连接中断，恢复失败，请重试或刷新状态。',
              retryable: true,
            }),
        perf: performance.now(),
      })
    }
  }

  async function runAction(action: StudentAction, explicitLessonId?: string): Promise<void> {
    const lessonId = explicitLessonId ?? stateRef.current.lessonId
    if (!lessonId) return
    if (busyRef.current) return
    busyRef.current = true
    const abort = new AbortController()
    abortRef.current = abort
    dispatch({ type: 'TURN_START', action, perf: performance.now() })
    let attempts = 0
    try {
      for (;;) {
        try {
          await transport.sendTurn(lessonId, action, {
            signal: abort.signal,
            onEvent: (event) => {
              dispatch({ type: 'TURN_EVENT', event, perf: performance.now() })
              if (event.type === 'turn_completed' && action.type === 'start') {
                const succeeded =
                  event.snapshot.prompt !== null ||
                  event.snapshot.version > action.expected_version ||
                  event.snapshot.status !== 'active'
                if (succeeded) clearStartAction(lessonId)
              }
            },
          })
          return
        } catch (raw) {
          if (isAbortError(raw)) return
          const error = isApiError(raw) ? raw : fromUnknownError(raw)
          if (error.code === 'turn_in_progress' || error.code === 'rate_limited' || errorStatus(error) === 429) {
            attempts += 1
            if (attempts <= 5 && !unmountedRef.current) {
              if (attempts === 1) {
                dispatch({ type: 'TOAST', message: error.message || '老师正在讲解，请稍候。' })
              }
              const waitMs = Math.min(Math.max(error.retryAfterMs ?? 400, 100), 5000)
              await sleep(waitMs)
              continue
            }
            dispatch({ type: 'TURN_HTTP_ERROR', action, error, perf: performance.now() })
            return
          }
          if (errorStatus(error) === 401 || error.code === 'unauthorized') {
            dispatch({ type: 'AUTH_REQUIRED' })
            return
          }
          if (errorStatus(error) === 404 || error.code === 'lesson_not_found') {
            clearStoredLessonForCurrent()
            clearStartAction(lessonId)
            dispatch({ type: 'OPEN_SCREEN', toast: '上次的课次已不存在，请重新开始。' })
            return
          }
          if (errorStatus(error) === 403 || error.code === 'forbidden') {
            dispatch({ type: 'FORBIDDEN', message: error.message || '没有权限访问该课次。' })
            return
          }
          if (error.code === 'version_conflict' && errorSnapshot(error)) {
            dispatch({ type: 'TURN_HTTP_ERROR', action, error, perf: performance.now() })
            return
          }
          const recoverable =
            error.code === 'network_error' ||
            error.code === 'stream_interrupted' ||
            error.retryable ||
            (errorStatus(error) !== undefined && (errorStatus(error) ?? 0) >= 500)
          if (recoverable) {
            await recoverAfterStreamFailure(lessonId, action)
            return
          }
          dispatch({ type: 'TURN_HTTP_ERROR', action, error, perf: performance.now() })
          if (error.code === 'action_not_allowed') {
            void refreshStateInternal(false)
          }
          return
        }
      }
    } finally {
      if (abortRef.current === abort) abortRef.current = null
      busyRef.current = false
    }
  }

  async function ensureActive(lessonId: string, snap: Snapshot): Promise<void> {
    let current = snap
    if (current.status === 'active' && current.in_progress_turn_id) {
      dispatch({ type: 'RECOVERY_START', message: '老师正在讲解，请稍候…' })
      let polls = 0
      try {
        while (current.in_progress_turn_id && polls < 60 && !unmountedRef.current) {
          await sleep(1000)
          current = await transport.getState(lessonId)
          polls += 1
          if (current.in_progress_turn_id) {
            dispatch({ type: 'RECOVERY_MESSAGE', message: '老师正在讲解，请稍候…' })
          }
        }
      } catch (raw) {
        if (isAbortError(raw)) return
        const error = isApiError(raw) ? raw : fromUnknownError(raw)
        if (handleStateAccessError(error, lessonId)) return
        dispatch({ type: 'RECOVERY_FAILED', error })
        return
      }
      if (unmountedRef.current) return
      dispatch({ type: 'RECOVERY_DONE', snapshot: current, perf: performance.now() })
    }

    if (current.status === 'active' && current.prompt === null && current.in_progress_turn_id === null) {
      if (isLessonOverdueSnapshot(current)) return
      if (busyRef.current) return
      const stored = readStartAction(lessonId)
      let startAction: StudentAction
      if (stored && stored.type === 'start' && stored.expected_version === current.version) {
        startAction = stored
      } else {
        startAction = {
          type: 'start',
          action_id: newActionId(),
          expected_version: current.version,
        }
      }
      writeStartAction(lessonId, startAction)
      await runAction(startAction, lessonId)
    }
  }

  async function refreshStateInternal(toastOnDone: boolean): Promise<void> {
    const lessonId = stateRef.current.lessonId
    if (!lessonId) return
    dispatch({ type: 'RECOVERY_START', message: '正在刷新状态…' })
    let current: Snapshot
    try {
      current = await transport.getState(lessonId)
      let polls = 0
      while (current.in_progress_turn_id && polls < 60 && !unmountedRef.current) {
        dispatch({ type: 'RECOVERY_MESSAGE', message: '老师正在讲解，正在等待最新状态…' })
        await sleep(1000)
        current = await transport.getState(lessonId)
        polls += 1
      }
    } catch (raw) {
      if (isAbortError(raw)) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (handleStateAccessError(error, lessonId)) return
      dispatch({ type: 'RECOVERY_FAILED', error })
      return
    }
    if (unmountedRef.current) return
    dispatch({
      type: 'RECOVERY_DONE',
      snapshot: current,
      perf: performance.now(),
      toast: toastOnDone ? '已刷新为最新状态' : undefined,
    })
    if (current.status === 'active' && current.prompt === null && !current.in_progress_turn_id) {
      await ensureActive(lessonId, current)
    }
  }

  async function boot(): Promise<void> {
    const runId = ++bootRunRef.current
    const stale = () => unmountedRef.current || runId !== bootRunRef.current
    dispatch({ type: 'BOOT_START' })
    try {
      const me = await transport.getMe()
      if (stale()) return
      dispatch({ type: 'AUTH_ME', me })
      await resumeWithMe(me, stale)
    } catch (raw) {
      if (stale()) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (errorStatus(error) === 401 || error.code === 'unauthorized') {
        dispatch({ type: 'AUTH_REQUIRED' })
        return
      }
      dispatch({ type: 'BOOT_ERROR', error })
    }
  }

  async function resumeWithMe(me: MeResponse, isStale?: () => boolean): Promise<void> {
    const stale = () => (isStale ? isStale() : unmountedRef.current)
    if (searchParams().get('reset') === '1') {
      clearAllStoredLessons()
    }
    const stored = readStoredLesson(me.student_id)
    if (!stored) {
      dispatch({ type: 'OPEN_SCREEN' })
      return
    }
    dispatch({ type: 'LOAD_START', lessonId: stored })
    try {
      const snapshot = await transport.getState(stored)
      if (stale()) return
      dispatch({
        type: 'SNAPSHOT_LOADED',
        lessonId: stored,
        snapshot,
        perf: performance.now(),
      })
      await ensureActive(stored, snapshot)
    } catch (raw) {
      if (stale()) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (errorStatus(error) === 401 || error.code === 'unauthorized') {
        dispatch({ type: 'AUTH_REQUIRED' })
        return
      }
      if (errorStatus(error) === 404 || error.code === 'lesson_not_found') {
        removeStoredLesson(me.student_id)
        dispatch({ type: 'OPEN_SCREEN', toast: '上次的课次已不存在，请重新开始。' })
        return
      }
      if (errorStatus(error) === 403 || error.code === 'forbidden') {
        dispatch({ type: 'FORBIDDEN', message: error.message || '没有权限访问该课次。' })
        return
      }
      dispatch({ type: 'BOOT_ERROR', error })
    }
  }

  async function loginDev(): Promise<void> {
    if (stateRef.current.authBusy) return
    const runId = ++bootRunRef.current
    const stale = () => unmountedRef.current || runId !== bootRunRef.current
    dispatch({ type: 'LOGIN_BUSY', busy: true })
    try {
      const me = await transport.devLogin()
      if (stale()) return
      dispatch({ type: 'AUTH_ME', me })
      await resumeWithMe(me, stale)
    } catch (raw) {
      if (stale()) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      dispatch({ type: 'LOGIN_ERROR', error })
    }
  }

  async function logout(): Promise<void> {
    busyRef.current = false
    abortRef.current?.abort()
    abortRef.current = null
    try {
      await transport.logout()
    } catch {
      // Even if logout fails, clear local state.
    }
    clearAllStoredLessons()
    dispatch({ type: 'AUTH_REQUIRED' })
  }

  async function openLessonInternal(isNext: boolean, chapterId?: string, mode?: 'resume' | 'remedial', assignment?: OpenLessonRequest['assignment']): Promise<void> {
    if (busyRef.current) return
    const s = stateRef.current
    if (isNext && s.openingNext) return
    if (!isNext && s.bootPhase !== 'open') return
    busyRef.current = true
    dispatch({ type: 'OPEN_START', isNext })
    let lessonId = ''
    let snapshot: Snapshot | null = null
    try {
      const res = await transport.openLesson({
        ...(assignment && { assignment }),
        chapter_id: isNext ? s.snapshot?.chapter.id : chapterId,
        ...(mode === 'resume' && { resume_only: true }),
        ...(mode === 'remedial' && { remedial: true }),
      })
      if (unmountedRef.current) return
      lessonId = res.lesson_id
      snapshot = res.snapshot
      const me = stateRef.current.me
      if (me) writeStoredLesson(me.student_id, lessonId)
      dispatch({
        type: 'OPEN_SUCCESS',
        lessonId,
        snapshot,
        perf: performance.now(),
        toast: isNext && res.created ? '已开始下一节' : undefined,
      })
    } catch (raw) {
      if (unmountedRef.current) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (errorStatus(error) === 401 || error.code === 'unauthorized') {
        dispatch({ type: 'AUTH_REQUIRED' })
        return
      }
      if (!assignment && (errorStatus(error) === 403 || error.code === 'forbidden')) {
        dispatch({ type: 'FORBIDDEN', message: error.message || '没有权限访问该课次。' })
        return
      }
      dispatch({ type: 'OPEN_ERROR', error })
      return
    } finally {
      busyRef.current = false
    }
    if (lessonId && snapshot) {
      await ensureActive(lessonId, snapshot)
    }
  }

  async function resyncState(): Promise<void> {
    const s = stateRef.current
    if (s.bootPhase !== 'lesson' || !s.lessonId || !s.snapshot) return
    if (s.busy !== 'idle' || busyRef.current) return
    const nowPerf = performance.now()
    if (nowPerf - lastResyncRef.current < 1200) return
    lastResyncRef.current = nowPerf
    const lessonId = s.lessonId
    try {
      const snap = await transport.getState(lessonId)
      if (unmountedRef.current) return
      const cur = stateRef.current
      if (cur.bootPhase !== 'lesson' || cur.busy !== 'idle') return
      if (snap.in_progress_turn_id) {
        await ensureActive(lessonId, snap)
        return
      }
      const versionChanged = cur.snapshot ? snap.version > cur.snapshot.version : false
      dispatch({
        type: 'SNAPSHOT_RESYNC',
        snapshot: snap,
        perf: performance.now(),
        toast: versionChanged ? '页面已更新为最新进度' : undefined,
      })
      if (snap.status === 'active' && snap.prompt === null && !isLessonOverdueSnapshot(snap)) {
        await ensureActive(lessonId, snap)
      }
    } catch (raw) {
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (errorStatus(error) === 401 || error.code === 'unauthorized') {
        dispatch({ type: 'AUTH_REQUIRED' })
      } else if (errorStatus(error) === 404 || error.code === 'lesson_not_found') {
        clearStoredLessonForCurrent()
        dispatch({ type: 'OPEN_SCREEN', toast: '上次的课次已不存在，请重新开始。' })
      } else if (errorStatus(error) === 403 || error.code === 'forbidden') {
        dispatch({ type: 'FORBIDDEN', message: error.message || '没有权限访问该课次。' })
      }
      // Network/transient resync errors are ignored (next focus/visibility retries).
    }
  }

  useEffect(() => {
    void boot()
    const onVisibility = () => {
      if (document.visibilityState === 'visible') void resyncState()
    }
    const onFocus = () => {
      void resyncState()
    }
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('focus', onFocus)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('focus', onFocus)
    }
  }, [])

  async function regrade(submissionId: string) {
    const { lessonId, busy, snapshot } = stateRef.current
    if (!lessonId || busy !== 'idle' || busyRef.current || snapshot?.in_progress_turn_id) return
    if (!snapshot?.regrades?.some(r => r.submission_id === submissionId && r.status === 'pending')) return
    busyRef.current = true
    dispatch({ type: 'RECOVERY_START', message: '正在重判原答…' })
    try {
      const updated = await transport.regrade(lessonId, submissionId)
      if (stateRef.current.lessonId !== lessonId || unmountedRef.current) return
      const result = updated.regrades?.find(r => r.submission_id === submissionId)
      dispatch({ type: 'RECOVERY_DONE', snapshot: updated, perf: performance.now(), toast: result?.feedback })
    } catch (raw) {
      if (stateRef.current.lessonId !== lessonId || unmountedRef.current) return
      const error = isApiError(raw) ? raw : fromUnknownError(raw)
      if (!handleStateAccessError(error, lessonId)) dispatch({ type: 'RECOVERY_FAILED', error })
    } finally {
      busyRef.current = false
    }
  }

  function performAction(actionId: string): void {
    const s = stateRef.current
    if (s.busy !== 'idle' || s.openingNext || busyRef.current) return
    const snapshot = s.snapshot
    if (!snapshot) return
    const prompt = snapshot.prompt
    if (!prompt) return

    if (actionId === 'question') {
      if (!hasQuestionAction(prompt)) return
      dispatch({ type: 'ASK_TOGGLE' })
      return
    }

    if (actionId === 'submit') {
      if (prompt.kind !== 'question') return
      const input = buildStudentInput(prompt, s.form.values)
      if (!input) return
      let thinkS: number | undefined
      if (s.questionShownAtPerf != null) {
        const seconds = (performance.now() - s.questionShownAtPerf) / 1000
        if (seconds > 0) thinkS = Math.round(seconds * 10) / 10
      }
      const action: StudentAction = {
        type: 'submit',
        action_id: newActionId(),
        expected_version: snapshot.version,
        input,
        ...(thinkS !== undefined ? { think_s: thinkS } : {}),
      }
      void runAction(action)
      return
    }

    if (actionId === 'check_step') {
      if (prompt.kind !== 'question') return
      const allowed = Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === 'check_step')
      if (!allowed) return
      const draft = buildCheckStepDraft(prompt, s.form.values)
      const action: StudentAction = {
        type: 'check_step',
        action_id: newActionId(),
        expected_version: snapshot.version,
        ...(draft !== undefined ? { draft } : {}),
      }
      void runAction(action)
      return
    }

    if (actionId === 'rephrase') {
      const allowed = Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === 'rephrase')
      if (!allowed) return
      const action: StudentAction = {
        type: 'rephrase',
        action_id: newActionId(),
        expected_version: snapshot.version,
      }
      void runAction(action)
      return
    }

    if (actionId === 'continue' || actionId === 'hint' || actionId === 'retry' || actionId === 'skip') {
      const allowed = Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === actionId)
      if (!allowed) return
      const action: StudentAction = {
        type: actionId,
        action_id: newActionId(),
        expected_version: snapshot.version,
      }
      void runAction(action)
    }
  }

  function settleExpired(): void {
    const s = stateRef.current
    if (s.busy !== 'idle' || busyRef.current) return
    const snapshot = s.snapshot
    if (!snapshot) return
    const action: StudentAction = {
      type: 'continue',
      action_id: newActionId(),
      expected_version: snapshot.version,
    }
    void runAction(action)
  }

  function sendAsk(): void {
    const s = stateRef.current
    if (s.busy !== 'idle' || busyRef.current) return
    const snapshot = s.snapshot
    if (!snapshot) return
    const prompt = snapshot.prompt
    if (!hasQuestionAction(prompt)) return
    const text = s.form.askDraft.trim()
    if (!text) return
    dispatch({ type: 'ASK_SENT' })
    const action: StudentAction = {
      type: 'question',
      text,
      action_id: newActionId(),
      expected_version: snapshot.version,
    }
    void runAction(action)
  }

  function retryFailed(): void {
    const s = stateRef.current
    if (s.busy !== 'idle' || busyRef.current) return
    const action = s.inlineError?.action ?? s.failedAction
    if (!action) return
    void runAction(action)
  }

  function setFieldValue(key: string, value: string): void {
    dispatch({ type: 'FORM_SET_VALUE', key, value })
  }

  function setAskDraft(draft: string): void {
    dispatch({ type: 'ASK_SET', draft })
  }

  function toggleAsk(): void {
    dispatch({ type: 'ASK_TOGGLE' })
  }

  function closeAsk(): void {
    dispatch({ type: 'ASK_TOGGLE', open: false })
  }

  function returnToOpenScreen(): void {
    clearStoredLessonForCurrent()
    if (stateRef.current.lessonId) clearStartAction(stateRef.current.lessonId)
    dispatch({ type: 'OPEN_SCREEN' })
  }

  return {
    state,
    timing,
    transportMode: transport.mode,
    loginDev: () => void loginDev(),
    logout: () => void logout(),
    retryBoot: () => void boot(),
    getChapters: transport.getChapters,
    openLesson: (id, mode, assignment) => void openLessonInternal(false, id, mode, assignment),
    nextLesson: mode => void openLessonInternal(true, undefined, mode),
    regrade: submissionId => void regrade(submissionId),
    performAction,
    settleExpired,
    sendAsk,
    retryFailed,
    refreshState: () => void refreshStateInternal(true),
    setFieldValue,
    setAskDraft,
    toggleAsk,
    closeAsk,
    returnToOpenScreen,
  }
}

export type { FormState }
