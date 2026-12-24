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

export interface ReadingControls {
  readingHistory: boolean
  overlayOpen: boolean
  returnToLatest: () => void
}

interface Props extends ReadingControls {
  controller: LessonController
  snapshot: Snapshot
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
    entry?.kind !== 'explain' || entry.incomplete || (latest?.kind === 'followup' && latest.incomplete) ||
    !entry.kp_id || entry.kp_id !== prompt.kp_id ||
    !entry.text.trim() || !(entry.segment_index >= 1 && entry.segment_index < entry.segment_total) ||
    controller.state.failedAction || controller.state.inlineError || controller.timing.lessonExpired
  ) return null

  return (
    <Countdown
      key={JSON.stringify([snapshot.lesson_id, entry.id])}
      {...props}
      duration={latest?.kind === 'followup'
        ? Math.max(readingMs(entry), readingMs({ ...entry, text: latest.answer }))
        : readingMs(entry)}
      afterQuestion={latest?.kind === 'followup'}
    />
  )
}

// Keep explicit pauses through a rephrase. Dock unmounts this component for
// ordinary questions, so a fresh followup snapshot starts paused by default.
function Countdown({ controller, snapshot, duration, afterQuestion, readingHistory, overlayOpen, returnToLatest }: Props & {
  duration: number
  afterQuestion: boolean
}) {
  const { askOpen, askDraft } = controller.state.form
  const [speed, setSpeed] = useState(savedSpeed)
  const [paused, setPaused] = useState(() =>
    afterQuestion || askOpen || !!askDraft || document.hidden || !navigator.onLine,
  )

  // Latch each interruption until the student explicitly resumes.
  const [previous, setPrevious] = useState({ askOpen, askDraft })
  if (previous.askOpen !== askOpen || previous.askDraft !== askDraft) {
    setPrevious({ askOpen, askDraft })
    if (askOpen || (askDraft && previous.askDraft !== askDraft)) setPaused(true)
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

  if (controller.state.busy !== 'idle') return null
  const stopped = paused || askOpen
  return (
    <div className="reading-pace">
      {speed ? (
        <>
          {readingHistory ? (
            <button type="button" className="btn secondary" onClick={returnToLatest}>
              {stopped ? '回到底部' : '回到底部继续'}
            </button>
          ) : <span>{stopped ? '已暂停' : '自动续讲'}</span>}
          <ReadingProgress
            key={snapshot.version}
            controller={controller}
            duration={duration}
            speed={speed}
            paused={stopped || readingHistory || overlayOpen}
            onPause={() => setPaused(true)}
          />
          {!readingHistory && (
            <button type="button" className="btn secondary" onClick={togglePause}>
              {stopped ? '继续' : '暂停'}
            </button>
          )}
        </>
      ) : <span>手动续讲</span>}
      <select aria-label="讲解速度" value={speed} onChange={event => changeSpeed(Number(event.target.value))}>
        {speeds.map(value => <option key={value} value={value}>{value ? `${value}×` : '手动'}</option>)}
      </select>
    </div>
  )
}

function ReadingProgress({ controller, duration, speed, paused, onPause }: {
  controller: LessonController
  duration: number
  speed: number
  paused: boolean
  onPause: () => void
}) {
  const [progress, setProgress] = useState(0)
  const elapsed = useRef(0)
  const pause = useEffectEvent(onPause)
  const advance = useEffectEvent(() => {
    if (!paused && speed && !controller.timing.lessonExpired) {
      controller.performAction('continue')
    }
  })

  useEffect(() => {
    if (paused || !speed) return
    let last = performance.now()
    const timer = window.setInterval(() => {
      if (document.hidden || !navigator.onLine) {
        pause()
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
  }, [speed, paused, duration])

  return <progress aria-label="本段阅读进度" value={progress} max={1} />
}
