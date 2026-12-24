import type {
  ApiError,
  MeResponse,
  Prompt,
  Snapshot,
  StreamHeader,
  StudentAction,
  TurnEvent,
} from '../api/contract'
import { errorSnapshot } from '../api/http'

export type BootPhase = 'booting' | 'login' | 'open' | 'loading' | 'lesson' | 'forbidden'
export type BusyState = 'idle' | 'opening' | 'streaming' | 'recovering'

export interface FormState {
  /** Form identity is the question_id (+ attempt epoch), never prompt_id. */
  questionId: string | null
  epoch: number
  values: Record<string, string>
  askOpen: boolean
  askDraft: string
}

export interface StreamRecord {
  streamId: string
  header: StreamHeader
  text: string
  ended: boolean
}

export interface InlineError {
  error: ApiError
  canRetry: boolean
  action: StudentAction | null
  field?: string
}

export interface ToastMessage {
  id: number
  message: string
}

export interface LessonState {
  bootPhase: BootPhase
  me: MeResponse | null
  lessonId: string | null
  snapshot: Snapshot | null
  /** performance.now() when the current snapshot's server_time_ms was received. */
  snapshotPerf: number
  busy: BusyState
  recovering: boolean
  recoveryMessage: string | null
  inFlightAction: StudentAction | null
  failedAction: StudentAction | null
  streams: Record<string, StreamRecord>
  streamOrder: string[]
  turnHadError: boolean
  inlineError: InlineError | null
  openError: ApiError | null
  openCompleteSnapshot: Snapshot | null
  bootError: ApiError | null
  loginError: ApiError | null
  authBusy: boolean
  forbiddenMessage: string | null
  toast: ToastMessage | null
  form: FormState
  questionShownAtPerf: number | null
  openingNext: boolean
}

export type LessonAction =
  | { type: 'BOOT_START' }
  | { type: 'BOOT_ERROR'; error: ApiError }
  | { type: 'AUTH_ME'; me: MeResponse }
  | { type: 'AUTH_REQUIRED' }
  | { type: 'LOGIN_BUSY'; busy: boolean }
  | { type: 'LOGIN_ERROR'; error: ApiError }
  | { type: 'LOAD_START'; lessonId: string }
  | { type: 'SNAPSHOT_LOADED'; lessonId: string; snapshot: Snapshot; perf: number }
  | { type: 'OPEN_SCREEN'; toast?: string }
  | { type: 'OPEN_START'; isNext: boolean }
  | { type: 'OPEN_SUCCESS'; lessonId: string; snapshot: Snapshot; perf: number; toast?: string }
  | { type: 'OPEN_ERROR'; error: ApiError }
  | { type: 'FORBIDDEN'; message: string }
  | { type: 'TURN_START'; action: StudentAction; perf: number }
  | { type: 'TURN_EVENT'; event: TurnEvent; perf: number }
  | { type: 'TURN_HTTP_ERROR'; action: StudentAction; error: ApiError; perf: number }
  | { type: 'RECOVERY_START'; message: string }
  | { type: 'RECOVERY_MESSAGE'; message: string }
  | { type: 'RECOVERY_DONE'; snapshot: Snapshot; perf: number; toast?: string }
  | { type: 'RECOVERY_FAILED'; error: ApiError }
  | { type: 'SNAPSHOT_RESYNC'; snapshot: Snapshot; perf: number; toast?: string }
  | { type: 'FORM_SET_VALUE'; key: string; value: string }
  | { type: 'ASK_TOGGLE'; open?: boolean }
  | { type: 'ASK_SET'; draft: string }
  | { type: 'ASK_SENT' }
  | { type: 'TOAST'; message: string }
  | { type: 'TOAST_CLEAR'; id: number }

export function emptyForm(): FormState {
  return { questionId: null, epoch: 0, values: {}, askOpen: false, askDraft: '' }
}

export function initialLessonState(): LessonState {
  return {
    bootPhase: 'booting',
    me: null,
    lessonId: null,
    snapshot: null,
    snapshotPerf: 0,
    busy: 'idle',
    recovering: false,
    recoveryMessage: null,
    inFlightAction: null,
    failedAction: null,
    streams: {},
    streamOrder: [],
    turnHadError: false,
    inlineError: null,
    openError: null,
    openCompleteSnapshot: null,
    bootError: null,
    loginError: null,
    authBusy: false,
    forbiddenMessage: null,
    toast: null,
    form: emptyForm(),
    questionShownAtPerf: null,
    openingNext: false,
  }
}

function makeToast(message: string): ToastMessage {
  return { id: Date.now() + Math.random(), message }
}

function hasQuestionAction(prompt: Prompt | null): boolean {
  if (!prompt) return false
  if (prompt.kind === 'summary') return false
  return Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === 'question')
}

function fieldFromError(error: ApiError): string | undefined {
  const field = error.details?.field
  return typeof field === 'string' ? field : undefined
}

function isNewQuestion(prev: Prompt | null, next: Prompt | null): boolean {
  if (!next || next.kind !== 'question') return false
  if (!prev || prev.kind !== 'question') return true
  const prevEpoch = prev.attempt?.current ?? 1
  const nextEpoch = next.attempt?.current ?? 1
  if (prev.question_id !== next.question_id) return true
  return prevEpoch !== nextEpoch
}

/**
 * P5 form policy:
 * - new question_id -> clear values + ask draft
 * - retry (same question_id, attempt epoch changes) -> preserve values, clear ask composer
 * - hint / followup (same question_id + epoch) -> preserve values, hints, ask draft/open
 * - feedback -> keep values keyed by question_id (needed for retry)
 * Hints themselves are rendered directly from prompt.hint / prompt.hints.
 */
function reconcileForm(form: FormState, prev: Prompt | null, next: Prompt | null): FormState {
  if (!next) return form
  if (next.kind === 'question') {
    const epoch = next.attempt?.current ?? 1
    if (form.questionId !== next.question_id) {
      return { questionId: next.question_id, epoch, values: {}, askOpen: false, askDraft: '' }
    }
    if (form.epoch !== epoch) {
      return { ...form, epoch, askOpen: false, askDraft: '' }
    }
    if (form.epoch === 0) return { ...form, epoch }
    return form
  }
  if (next.kind === 'feedback') {
    if (form.questionId !== next.question_id) {
      return { questionId: next.question_id, epoch: 0, values: {}, askOpen: false, askDraft: '' }
    }
    return form
  }
  if (next.kind === 'summary') {
    return emptyForm()
  }
  // continue: keep ask composer/draft; the next new question clears if needed.
  void prev
  return form
}

function applySnapshotReplacement(
  state: LessonState,
  snapshot: Snapshot,
  perf: number,
  opts: { forceResetForm?: boolean; clearErrors?: boolean; toast?: string; lessonId?: string } = {},
): LessonState {
  const prevPrompt = opts.forceResetForm ? null : (state.snapshot?.prompt ?? null)
  const nextPrompt = snapshot.prompt
  const form = reconcileForm(state.form, prevPrompt, nextPrompt)
  const newQ = opts.forceResetForm || isNewQuestion(prevPrompt, nextPrompt)
  const questionShownAtPerf = newQ && nextPrompt?.kind === 'question' ? perf : state.questionShownAtPerf
  const toast = opts.toast ? makeToast(opts.toast) : state.toast
  return {
    ...state,
    bootPhase: 'lesson',
    lessonId: opts.lessonId ?? snapshot.lesson_id,
    snapshot,
    snapshotPerf: perf,
    busy: 'idle',
    recovering: false,
    recoveryMessage: null,
    inFlightAction: null,
    streams: {},
    streamOrder: [],
    turnHadError: false,
    inlineError: opts.clearErrors ? null : state.inlineError,
    failedAction: opts.clearErrors ? null : state.failedAction,
    openError: opts.clearErrors ? null : state.openError,
    bootError: null,
    form,
    questionShownAtPerf,
    openingNext: false,
    toast,
  }
}

export function lessonReducer(state: LessonState, action: LessonAction): LessonState {
  switch (action.type) {
    case 'BOOT_START':
      return {
        ...state,
        bootPhase: 'booting',
        bootError: null,
        forbiddenMessage: null,
        loginError: null,
      }

    case 'BOOT_ERROR':
      return {
        ...state,
        bootPhase: 'booting',
        bootError: action.error,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
      }

    case 'AUTH_ME':
      return { ...state, me: action.me, loginError: null, authBusy: false }

    case 'AUTH_REQUIRED': {
      const fresh = initialLessonState()
      return { ...fresh, bootPhase: 'login' }
    }

    case 'LOGIN_BUSY':
      return { ...state, authBusy: action.busy, loginError: action.busy ? null : state.loginError }

    case 'LOGIN_ERROR':
      return { ...state, authBusy: false, loginError: action.error }

    case 'LOAD_START':
      return {
        ...state,
        bootPhase: 'loading',
        lessonId: action.lessonId,
        snapshot: null,
        snapshotPerf: 0,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
        inFlightAction: null,
        failedAction: null,
        streams: {},
        streamOrder: [],
        turnHadError: false,
        inlineError: null,
        openError: null,
        openCompleteSnapshot: null,
        bootError: null,
        forbiddenMessage: null,
        form: emptyForm(),
        questionShownAtPerf: null,
        openingNext: false,
      }

    case 'SNAPSHOT_LOADED':
      return applySnapshotReplacement(state, action.snapshot, action.perf, {
        forceResetForm: true,
        clearErrors: true,
        lessonId: action.lessonId,
      })

    case 'OPEN_SCREEN':
      return {
        ...state,
        bootPhase: 'open',
        lessonId: null,
        snapshot: null,
        snapshotPerf: 0,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
        inFlightAction: null,
        failedAction: null,
        streams: {},
        streamOrder: [],
        turnHadError: false,
        inlineError: null,
        openError: null,
        openCompleteSnapshot: null,
        bootError: null,
        forbiddenMessage: null,
        form: emptyForm(),
        questionShownAtPerf: null,
        openingNext: false,
        toast: action.toast ? makeToast(action.toast) : state.toast,
      }

    case 'OPEN_START':
      return {
        ...state,
        busy: 'opening',
        openingNext: action.isNext,
        openError: null,
        openCompleteSnapshot: action.isNext ? state.openCompleteSnapshot : null,
        inlineError: action.isNext ? null : state.inlineError,
        failedAction: null,
      }

    case 'OPEN_SUCCESS': {
      const changedLesson = state.lessonId !== action.lessonId
      const base = applySnapshotReplacement(state, action.snapshot, action.perf, {
        forceResetForm: changedLesson || !state.snapshot,
        clearErrors: true,
        toast: action.toast,
        lessonId: action.lessonId,
      })
      return {
        ...base,
        bootPhase: 'lesson',
        openError: null,
        openCompleteSnapshot: null,
        forbiddenMessage: null,
        openingNext: false,
      }
    }

    case 'OPEN_ERROR': {
      const inLesson = state.bootPhase === 'lesson' && Boolean(state.snapshot)
      if (inLesson) {
        return {
          ...state,
          busy: 'idle',
          openingNext: false,
          inlineError: {
            error: action.error,
            canRetry: false,
            action: null,
            field: fieldFromError(action.error),
          },
        }
      }
      return {
        ...state,
        busy: 'idle',
        openingNext: false,
        openError: action.error,
        openCompleteSnapshot:
          action.error.code === 'chapter_complete' ? (errorSnapshot(action.error) ?? null) : null,
      }
    }

    case 'FORBIDDEN':
      return {
        ...state,
        bootPhase: 'forbidden',
        forbiddenMessage: action.message,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
        streams: {},
        streamOrder: [],
        inFlightAction: null,
        failedAction: null,
        openingNext: false,
      }

    case 'TURN_START':
      return {
        ...state,
        busy: 'streaming',
        inFlightAction: action.action,
        failedAction: null,
        inlineError: null,
        openError: null,
        streams: {},
        streamOrder: [],
        turnHadError: false,
        recovering: false,
        recoveryMessage: null,
        openingNext: false,
      }

    case 'TURN_EVENT': {
      const event = action.event
      switch (event.type) {
        case 'turn_started':
          return { ...state, busy: 'streaming' }

        case 'stream_started': {
          const header = event.stream
          if (!header || (header.kind !== 'explain' && header.kind !== 'followup')) return state
          if (state.streams[header.stream_id]) return state
          const record: StreamRecord = {
            streamId: header.stream_id,
            header,
            text: '',
            ended: false,
          }
          return {
            ...state,
            streams: { ...state.streams, [header.stream_id]: record },
            streamOrder: [...state.streamOrder, header.stream_id],
          }
        }

        case 'stream_delta': {
          const record = state.streams[event.stream_id]
          if (!record) return state
          return {
            ...state,
            streams: {
              ...state.streams,
              [event.stream_id]: { ...record, text: record.text + event.text },
            },
          }
        }

        case 'stream_ended': {
          const record = state.streams[event.stream_id]
          if (!record) return state
          return {
            ...state,
            streams: {
              ...state.streams,
              [event.stream_id]: { ...record, text: event.replacement_text ?? record.text, ended: true },
            },
          }
        }

        case 'prompt': {
          if (!state.snapshot) return state
          const prevPrompt = state.snapshot.prompt
          const nextSnapshot: Snapshot = { ...state.snapshot, prompt: event.prompt }
          const form = reconcileForm(state.form, prevPrompt, event.prompt)
          const questionShownAtPerf = isNewQuestion(prevPrompt, event.prompt)
            ? action.perf
            : state.questionShownAtPerf
          return {
            ...state,
            snapshot: nextSnapshot,
            form,
            questionShownAtPerf,
          }
        }

        case 'error': {
          const actionForRetry = state.failedAction ?? state.inFlightAction
          const retryable = Boolean(event.error.retryable)
          return {
            ...state,
            turnHadError: true,
            failedAction: retryable ? actionForRetry : null,
            inlineError: {
              error: event.error,
              canRetry: retryable,
              action: retryable ? actionForRetry : null,
              field: fieldFromError(event.error),
            },
          }
        }

        case 'turn_completed': {
          const prevPrompt = state.snapshot?.prompt ?? null
          const nextSnapshot = event.snapshot
          const hadError = state.turnHadError
          // T16 helpers must not toggle the ask composer or clear drafts.
          const helperAction =
            state.inFlightAction?.type === 'rephrase' ||
            state.inFlightAction?.type === 'check_step' ||
            state.inFlightAction?.type === 'skip'
          let form = reconcileForm(state.form, prevPrompt, nextSnapshot.prompt)
          if (
            !hadError &&
            !helperAction &&
            form.askDraft.trim().length > 0 &&
            hasQuestionAction(nextSnapshot.prompt) &&
            !form.askOpen
          ) {
            form = { ...form, askOpen: true }
          }
          const questionShownAtPerf = isNewQuestion(prevPrompt, nextSnapshot.prompt)
            ? action.perf
            : state.questionShownAtPerf
          return {
            ...state,
            bootPhase: 'lesson',
            snapshot: nextSnapshot,
            snapshotPerf: action.perf,
            streams: {},
            streamOrder: [],
            busy: 'idle',
            recovering: false,
            recoveryMessage: null,
            inFlightAction: null,
            turnHadError: false,
            inlineError: hadError ? state.inlineError : null,
            failedAction: hadError ? state.failedAction : null,
            form,
            questionShownAtPerf,
            openError: hadError ? state.openError : null,
            openingNext: false,
          }
        }

        default:
          // Unknown turn event types are ignored (forward-compatible).
          return state
      }
    }

    case 'TURN_HTTP_ERROR': {
      const error = action.error
      const conflictSnapshot = error.code === 'version_conflict' ? errorSnapshot(error) : undefined
      if (conflictSnapshot) {
        const base = applySnapshotReplacement(state, conflictSnapshot, action.perf, {
          clearErrors: true,
          toast: error.message || '页面已更新为最新进度',
        })
        return {
          ...base,
          failedAction: null,
          inFlightAction: null,
          turnHadError: false,
        }
      }
      const field = fieldFromError(error)
      const retryable = Boolean(error.retryable)
      return {
        ...state,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
        streams: {},
        streamOrder: [],
        inFlightAction: null,
        turnHadError: false,
        failedAction: retryable ? action.action : null,
        inlineError: {
          error,
          canRetry: retryable,
          action: retryable ? action.action : null,
          field,
        },
      }
    }

    case 'RECOVERY_START':
      return {
        ...state,
        busy: 'recovering',
        recovering: true,
        recoveryMessage: action.message,
        streams: {},
        streamOrder: [],
        inFlightAction: null,
        turnHadError: false,
        inlineError: null,
      }

    case 'RECOVERY_MESSAGE':
      return { ...state, recoveryMessage: action.message }

    case 'RECOVERY_DONE': {
      const base = applySnapshotReplacement(state, action.snapshot, action.perf, {
        clearErrors: true,
        toast: action.toast,
      })
      return {
        ...base,
        failedAction: null,
        inFlightAction: null,
        turnHadError: false,
        inlineError: null,
        openError: null,
      }
    }

    case 'RECOVERY_FAILED':
      return {
        ...state,
        busy: 'idle',
        recovering: false,
        recoveryMessage: null,
        inlineError: {
          error: action.error,
          canRetry: true,
          action: state.failedAction,
          field: fieldFromError(action.error),
        },
      }

    case 'SNAPSHOT_RESYNC': {
      if (state.bootPhase !== 'lesson' || !state.snapshot || state.busy !== 'idle') return state
      if (action.snapshot.version < state.snapshot.version) return state
      const versionChanged = action.snapshot.version > state.snapshot.version
      const base = applySnapshotReplacement(state, action.snapshot, action.perf, {
        clearErrors: versionChanged,
        toast: action.toast,
      })
      return {
        ...base,
        inlineError: versionChanged ? null : state.inlineError,
        failedAction: versionChanged ? null : state.failedAction,
        turnHadError: false,
      }
    }

    case 'FORM_SET_VALUE':
      return {
        ...state,
        form: {
          ...state.form,
          values: { ...state.form.values, [action.key]: action.value },
        },
      }

    case 'ASK_TOGGLE':
      return {
        ...state,
        form: {
          ...state.form,
          askOpen: action.open === undefined ? !state.form.askOpen : action.open,
        },
      }

    case 'ASK_SET':
      return {
        ...state,
        form: { ...state.form, askDraft: action.draft },
      }

    case 'ASK_SENT':
      return {
        ...state,
        form: { ...state.form, askDraft: '', askOpen: true },
      }

    case 'TOAST':
      return { ...state, toast: makeToast(action.message) }

    case 'TOAST_CLEAR':
      if (!state.toast || state.toast.id !== action.id) return state
      return { ...state, toast: null }

    default:
      return state
  }
}
