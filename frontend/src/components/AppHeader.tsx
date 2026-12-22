import type { ReactNode } from 'react'
import type { LessonController } from '../state/useLessonController'
import { formatCountdown } from '../state/timing'

function chapterLabel(chapterId: string): string {
  const match = /^ch(\d+)/i.exec(chapterId)
  return match ? `Chapter ${match[1]}` : 'Course'
}

export function AppHeader({ controller }: { controller: LessonController }) {
  const { state, timing } = controller
  const snapshot = state.snapshot
  if (!snapshot) return null

  const subject = snapshot.chapter.subject || '课堂'
  const title = snapshot.chapter.title
  const summaryEnded =
    snapshot.status === 'ended' && snapshot.prompt?.kind === 'summary'
  const timeoutEnded = summaryEnded && snapshot.lesson.ended_reason === 'timeout'
  const lessonExpired = timing.lessonExpired

  let timerText: ReactNode
  let warn = false
  if (summaryEnded && !timeoutEnded) {
    timerText = '本节已结束'
  } else if (timeoutEnded || lessonExpired) {
    timerText = '本节时间已到'
    warn = true
  } else if (timing.lessonMs !== null) {
    timerText = (
      <>
        本节剩余 <b>{formatCountdown(timing.lessonMs)}</b>
      </>
    )
    warn = timing.lessonMs > 0 && timing.lessonMs <= 5 * 60 * 1000
  } else {
    timerText = '课堂进行中'
  }

  return (
    <header className="app-header">
      <div className="wordmark">
        AI Teacher <small>Leaving Cert</small>
      </div>
      <div className="header-divider" />
      <div className="course-meta">
        <div className="eyebrow">
          {subject} · {chapterLabel(snapshot.chapter.id)}
        </div>
        <div className="title">{title}</div>
      </div>
      <div className="header-spacer" />
      <button type="button" className="btn ghost" onClick={controller.returnToOpenScreen}
        disabled={state.busy !== 'idle' || state.recovering} title="返回目录，课堂计时继续">
        选章
      </button>
      <div className={`timer ${warn ? 'warn' : ''}`} role="timer" aria-live="polite">
        <span className="dot" />
        {timerText}
      </div>
      <button
        type="button"
        className="btn ghost header-logout"
        onClick={controller.logout}
        aria-label="退出登录"
      >
        退出
      </button>
    </header>
  )
}
