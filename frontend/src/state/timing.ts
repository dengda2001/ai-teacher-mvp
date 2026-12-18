import type { Deadline, Snapshot } from '../api/contract'

export interface Timing {
  lessonDeadline: Deadline | null
  reviewDeadline: Deadline | null
  lessonMs: number | null
  reviewMs: number | null
  isReviewStage: boolean
  /** Derived lesson-overdue state (active lesson past ends_at; does not mutate status). */
  lessonExpired: boolean
  reviewExpired: boolean
  /** Lesson expiry wins when both deadlines have passed. */
  expiredKind: 'lesson' | 'review' | null
}

export function isReviewStagePrompt(prompt: Snapshot['prompt']): boolean {
  if (!prompt) return false
  if (prompt.kind === 'question') return prompt.stage === 'review'
  if (prompt.kind === 'feedback') return prompt.stage === 'review'
  return false
}

export function deadlineOf(snapshot: Snapshot, kind: Deadline['kind']): Deadline | null {
  return snapshot.deadlines?.find((d) => d.kind === kind) ?? null
}

export function computeTiming(
  snapshot: Snapshot | null,
  snapshotPerf: number,
  perfNow: number,
): Timing {
  if (!snapshot) {
    return {
      lessonDeadline: null,
      reviewDeadline: null,
      lessonMs: null,
      reviewMs: null,
      isReviewStage: false,
      lessonExpired: false,
      reviewExpired: false,
      expiredKind: null,
    }
  }
  const lessonDeadline = deadlineOf(snapshot, 'lesson')
  const reviewDeadline = deadlineOf(snapshot, 'review')
  const elapsed = Math.max(0, perfNow - snapshotPerf)
  const serverNow = snapshot.server_time_ms + elapsed
  const lessonMs = lessonDeadline ? lessonDeadline.at_ms - serverNow : null
  const reviewMs = reviewDeadline ? reviewDeadline.at_ms - serverNow : null
  const isReviewStage = isReviewStagePrompt(snapshot.prompt)
  const active = snapshot.status === 'active'
  const lessonExpired = active && lessonMs !== null && lessonMs <= 0
  const reviewExpired =
    active && !lessonExpired && isReviewStage && reviewMs !== null && reviewMs <= 0
  return {
    lessonDeadline,
    reviewDeadline,
    lessonMs,
    reviewMs,
    isReviewStage,
    lessonExpired,
    reviewExpired,
    expiredKind: lessonExpired ? 'lesson' : reviewExpired ? 'review' : null,
  }
}

export function formatCountdown(ms: number): string {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

export function isLessonOverdueSnapshot(snapshot: Snapshot): boolean {
  if (snapshot.status !== 'active') return false
  const deadline = deadlineOf(snapshot, 'lesson')
  return Boolean(deadline && deadline.at_ms <= snapshot.server_time_ms)
}
