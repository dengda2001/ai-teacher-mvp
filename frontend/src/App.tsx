import { OpenMaicLesson } from './components/OpenMaicLesson'
import { resolveTransportMode } from './api/transport'
import { FigureMedia } from './components/FigureMedia'
import { useEffect, useRef, useState } from 'react'
import type { VisualView } from './api/contract'
import { AppHeader } from './components/AppHeader'
import { Dock } from './components/Dock'
import { ForbiddenScreen } from './components/ForbiddenScreen'
import { LoadingScreen } from './components/LoadingScreen'
import { LoginScreen } from './components/LoginScreen'
import { MobileProgress } from './components/MobileProgress'
import { OpenLessonScreen } from './components/OpenLessonScreen'
import { Rail } from './components/Rail'
import { Timeline } from './components/Timeline'
import { Toast } from './components/Toast'
import type { LessonController } from './state/useLessonController'
import { useLessonController } from './state/useLessonController'

function LessonView({ controller }: { controller: LessonController }) {
  const { state } = controller
  const snapshot = state.snapshot
  const [railOpenLesson, setRailOpenLesson] = useState<string | null>(null)
  const [nativeOpen, setNativeOpen] = useState(false)
  const [readingHistory, setReadingHistory] = useState(false)
  const timelineRef = useRef<HTMLElement>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [zoom, setZoom] = useState<VisualView | null>(null)

  function returnToLatest() {
    const timeline = timelineRef.current
    if (timeline) timeline.scrollTop = timeline.scrollHeight
  }

  function openFigure(visual: VisualView) {
    setZoom(visual)
    dialogRef.current?.showModal()
  }

  const lessonKey = snapshot?.lesson_id ?? null
  const railOpen = railOpenLesson !== null && railOpenLesson === lessonKey
  const setRailOpen = (open: boolean) => setRailOpenLesson(open ? lessonKey : null)

  useEffect(() => {
    if (!railOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setRailOpenLesson(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [railOpen])

  if (!snapshot) return null

  return (
    <div className={`app ${railOpen ? 'rail-open' : ''}`}>
      <AppHeader controller={controller} />
      <div className="app-body">
        <aside className="rail" id="kp-rail" aria-label="本章进度">
          <Rail
            snapshot={snapshot}
            prompt={snapshot.prompt}
            onCloseRail={() => setRailOpen(false)}
            onLogout={controller.logout}
          />
        </aside>
        <div
          className="rail-backdrop"
          onClick={() => setRailOpen(false)}
          aria-hidden="true"
        />
        <main className="workspace">
          <MobileProgress
            snapshot={snapshot}
            prompt={snapshot.prompt}
            railOpen={railOpen}
            onToggle={() => setRailOpen(!railOpen)}
          />
          {resolveTransportMode() === 'live' && (
            <OpenMaicLesson key={snapshot.lesson_id + '-' + snapshot.version} snapshot={snapshot} onNativeOpen={setNativeOpen} />
          )}
          <Timeline
            snapshot={snapshot}
            state={state}
            scrollRef={timelineRef}
            onHistoryChange={setReadingHistory}
            onZoom={openFigure}
          />
          <dialog className="figure-dialog" ref={dialogRef} aria-label="图示放大" onClose={() => setZoom(null)}>
            <button type="button" className="btn secondary" onClick={() => dialogRef.current?.close()}>关闭</button>
            {zoom && <FigureMedia visual={zoom} expanded onToggle={() => dialogRef.current?.close()} />}
          </dialog>
          <div className="dock-wrap">
            <Dock
              controller={controller}
              readingHistory={readingHistory}
              overlayOpen={railOpen || !!zoom || nativeOpen}
              returnToLatest={returnToLatest}
            />
          </div>
        </main>
      </div>
    </div>
  )
}

export default function App() {
  const controller = useLessonController()
  const { state } = controller

  let screen
  switch (state.bootPhase) {
    case 'login':
      screen = (
        <LoginScreen
          authBusy={state.authBusy}
          loginError={state.loginError}
          onLogin={controller.loginDev}
        />
      )
      break
    case 'open':
      screen = (
        <OpenLessonScreen
          me={state.me}
          busy={state.busy === 'opening'}
          openError={state.openError}
          openCompleteSnapshot={state.openCompleteSnapshot}
          onOpen={controller.openLesson}
          getChapters={controller.getChapters}
          onLogout={controller.logout}
        />
      )
      break
    case 'forbidden':
      screen = (
        <ForbiddenScreen
          message={state.forbiddenMessage}
          onRetry={controller.retryBoot}
          onLogout={controller.logout}
        />
      )
      break
    case 'lesson':
      screen = state.snapshot ? (
        <LessonView controller={controller} />
      ) : (
        <LoadingScreen
          bootError={state.bootError}
          me={state.me}
          onRetry={controller.retryBoot}
          onLogout={controller.logout}
        />
      )
      break
    case 'booting':
    case 'loading':
    default:
      screen = (
        <LoadingScreen
          bootError={state.bootError}
          me={state.me}
          onRetry={controller.retryBoot}
          onLogout={controller.logout}
        />
      )
      break
  }

  return (
    <>
      {screen}
      <Toast toast={state.toast} />
    </>
  )
}
