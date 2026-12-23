import { useEffect, useEffectEvent, useRef, useState } from 'react'
import type { ExplainEntry, Snapshot } from '../api/contract'
import type { LessonController } from '../state/useLessonController'

const speedKey = 'lesson.readingSpeed'
const speeds = [0.75, 1, 1.5, 0]

function savedSpeed() {
  try {
    const speed = Number(localStorage.getItem(speedKey) ?? 1)
    return speeds.includes(speed) ? speed : 1
  } catch {
    return 1
  }
}

function readingMs(entry: ExplainEntry) {
  const characters = entry.text.replace(/\s/g, '').length
  const seconds = characters / 5 + (entry.equations?.length ?? 0) * 4 + (entry.visuals?.length ?? 0) * 6
  return Math.max(6, seconds) * 1000
}

interface Props {
  controller: LessonController
  snapshot: Snapshot
  readingHistory: boolean
}

export function ReadingPace(props: Props) {
  const { snapshot, controller } = props
  const { prompt, timeline } = snapshot
  const latest = timeline.at(-1)
  const entry = timeline.findLast(item => item.kind !== 'followup')
  if (
    snapshot.status !== 'active' || snapshot.in_progress_turn_id ||
    prompt?.kind !== 'continue' || prompt.stage !== 'explain' ||
    !prompt.actions.some(action => action.id === 'continue') ||
    entry?.kind !== 'explain' || !entry.kp_id || entry.kp_id !== prompt.kp_id ||
    !entry.text.trim() || !(entry.segment_index >= 1 && entry.segment_index < entry.segment_total) ||
    controller.state.failedAction || controller.state.inlineError || controller.timing.lessonExpired
  ) return null

  return (
    <Countdown
      key={JSON.stringify([snapshot.lesson_id, snapshot.version, prompt.prompt_id, entry.id])}
      {...props}
      duration={readingMs(entry)}
      afterQuestion={latest?.kind === 'followup'}
    />
  )
}

function Countdown({ controller, duration, afterQuestion, readingHistory }: Props & {
  duration: number
  afterQuestion: boolean
}) {
  const { askOpen, askDraft } = controller.state.form
  const [speed, setSpeed] = useState(savedSpeed)
  const [paused, setPaused] = useState(() =>
    afterQuestion || askOpen || !!askDraft || readingHistory || document.hidden || !navigator.onLine,
  )
  const [progress, setProgress] = useState(0)
  const elapsed = useRef(0)
  const blocked = askOpen || readingHistory

  // Latch each interruption until the student explicitly resumes.
  const [previous, setPrevious] = useState({ blocked, askDraft })
  if (previous.blocked !== blocked || previous.askDraft !== askDraft) {
    setPrevious({ blocked, askDraft })
    if (blocked || (askDraft && previous.askDraft !== askDraft)) setPaused(true)
  }

  useEffect(() => {
    const pause = () => setPaused(true)
    document.addEventListener('visibilitychange', pause)
    window.addEventListener('offline', pause)
    window.addEventListener('pagehide', pause)
    return () => {
      document.removeEventListener('visibilitychange', pause)
      window.removeEventListener('offline', pause)
      window.removeEventListener('pagehide', pause)
    }
  }, [])

  const advance = useEffectEvent(() => {
    if (!paused && !blocked && speed && !controller.timing.lessonExpired) {
      controller.performAction('continue')
    }
  })

  useEffect(() => {
    if (paused || blocked || !speed) return
    let last = performance.now()
    const timer = window.setInterval(() => {
      if (document.hidden || !navigator.onLine) {
        setPaused(true)
        return
      }
      const now = performance.now()
      elapsed.current += (now - last) * speed
      last = now
      setProgress(Math.min(1, elapsed.current / duration))
      if (elapsed.current >= duration) {
        clearInterval(timer)
        advance()
      }
    }, 100)
    return () => clearInterval(timer)
  }, [speed, paused, blocked, duration])

  function changeSpeed(value: number) {
    setSpeed(value)
    try {
      localStorage.setItem(speedKey, String(value))
    } catch {
      // Storage may be unavailable in private browsing.
    }
  }

  function togglePause() {
    if (paused && askOpen) controller.closeAsk()
    setPaused(!paused)
  }

  return (
    <div className="reading-pace">
      {speed ? (
        <>
          <span>{readingHistory ? '回到底部继续' : paused || blocked ? '已暂停' : '自动续讲'}</span>
          <progress aria-label="本段阅读进度" value={progress} max={1} />
          <button type="button" className="btn secondary" disabled={readingHistory} onClick={togglePause}>
            {paused || blocked ? '继续' : '暂停'}
          </button>
        </>
      ) : <span>手动续讲</span>}
      <select aria-label="讲解速度" value={speed} onChange={event => changeSpeed(Number(event.target.value))}>
        {speeds.map(value => <option key={value} value={value}>{value ? `${value}×` : '手动'}</option>)}
      </select>
    </div>
  )
}
