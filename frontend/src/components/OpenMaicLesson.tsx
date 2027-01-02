import { baseUrl, boardPreview } from '../api/baseUrl'
import { OpenMaicTeaching, type TeachingState } from './OpenMaicTeaching'
import { OpenMaicFrame } from './OpenMaicFrame'
import { useCallback, useEffect, useState } from 'react'
import { requestJson } from '../api/http'
import type { Snapshot } from '../api/contract'
import './openmaic.css'

type Plan = {
  board?: { component: string; planVersion?: string; interactionId?: string }
  evidence: { action: { targets?: string[]; variables?: { name: string; min: number; max: number }[] } }
  scene: { id: string; title: string; actions: { type: string; text?: string; target?: string }[] }
}
export type Classroom = TeachingState & {
  cues?: Record<string, {
    options: string[]; action_index: number; interactionId: string; lessonSessionId: string; sceneId: string
    anchorId: string; prompt: string; promptVersion: string; closed?: boolean
  }>
  runtime_scenes: Record<string, string>
  outcome?: { decision: string }
  available: true
  runtime_course_id?: string
  current_scene_id: string | null
  expected_version: number
  binding: { student_id: string; lesson_id: string; course_id: string; course_version: number }
  gate: { locked: boolean }
  conversation: null | { mode: string; awaiting_answer: boolean; responder_id: string }
  restore: null | { payload: { scene_id: string; action_index: number } }
  plans: Plan[]
  last_classroom_seq: number
}
type Response = Classroom | { available: false }

function nativeUrl(id?: string) {
  const rehearsal = import.meta.env.DEV && location.origin === 'http://127.0.0.1:5173' &&
    new URLSearchParams(location.search).get('maic') === 'local'
  const local = new URLSearchParams(location.search).get('focus') === '1'
    ? 'http://127.0.0.1:3101' : 'http://127.0.0.1:3091'
  const origin = rehearsal ? local : import.meta.env.VITE_MAIC_ORIGIN
  if (!origin || !id || !/^[\w-]+$/.test(id)) return
  try {
    const url = new URL('/classroom/' + id, origin)
    if (url.protocol === 'https:' || (url.protocol === 'http:' && url.hostname === '127.0.0.1')) return url.href
  } catch { return }
}

export function OpenMaicLesson({ snapshot, onNativeOpen }: {
  snapshot: Snapshot; onNativeOpen: (open: boolean) => void
}) {
  const [room, setRoom] = useState<Response>()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [embedded, setEmbedded] = useState(false)
  const close = useCallback((next?: Classroom) => {
    setEmbedded(false)
    if (next) setRoom(next)
    else setFailed(true)
  }, [])
  useEffect(() => {
    if (!embedded) return
    onNativeOpen(true)
    return () => onNativeOpen(false)
  }, [embedded, onNativeOpen])
  const [text, setText] = useState('')
  const path = '/api/lessons/' + encodeURIComponent(snapshot.lesson_id) + '/openmaic'
  useEffect(() => {
    const abort = new AbortController()
    requestJson<Response>(path, { baseUrl, signal: abort.signal })
      .then(value => { if (!abort.signal.aborted) setRoom(value) })
      .catch(() => { /* The ordinary lesson remains available. */ })
    return () => abort.abort()
  }, [path])

  if (failed) return <p className="maic-note" role="status">互动课堂已断开，请继续使用下方课程。刷新可重新连接。</p>
  if (!room?.available || room.binding.lesson_id !== snapshot.lesson_id ||
      room.expected_version !== snapshot.version || snapshot.in_progress_turn_id) return null
  const { binding, conversation, gate, plans, restore } = room
  if (gate.locked) return <p className="maic-note">请先完成当前必答题。需要帮助时请使用题目下方的提示或提问。</p>
  const plan = plans.find(p => p.scene.id === room.current_scene_id)
  if (!plan) return null
  const sentences = plan.scene.actions.map((action, index) => ({ ...action, index }))
    .filter(a => a.type === 'speech' && a.text)
  const active = restore?.payload.scene_id === plan.scene.id ? restore.payload.action_index : -1
  const current = Math.max(0, sentences.findIndex(s => s.index === active))
  const sceneId = plan.scene.id
  const href = nativeUrl(room.runtime_course_id)

  async function send(type: string, payload: Record<string, unknown> = {}) {
    if (!room?.available || busy) return
    setBusy(true)
    try {
      const next = await requestJson<Response>(path, {
        method: 'POST', baseUrl,
        body: JSON.stringify({
          binding, type, payload, expected_version: snapshot.version,
          classroom_seq: room.last_classroom_seq + 1, message_id: crypto.randomUUID(),
        }),
      })
      if (next.available && next.outcome && next.outcome.decision !== 'accept') throw Error('课堂事件被拒绝')
      setRoom(next)
      setText('')
      return next
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }
  function read(index: number) {
    return send('playback.breakpoint_saved', {
      scene_id: sceneId, action_index: sentences[index].index, paused_reason: 'reading',
    })
  }
  async function enterNative() {
    if (busy || embedded) return
    // Recheck cohort, version and gate before mounting the native player.
    const restoring = room?.available && room.waitState
    if (restoring) setBusy(true)
    const next = restoring ? await requestJson<Response>(path, { baseUrl, cache: 'no-store' }).catch(() => null) : await read(current)
    if (restoring) setBusy(false)
    if (next?.available && !next.gate.locked && !next.conversation &&
        next.expected_version === snapshot.version && next.binding.course_id === binding.course_id &&
        next.binding.course_version === binding.course_version && href && nativeUrl(next.runtime_course_id) === href) {
      if (next.current_scene_id && next.runtime_scenes?.[next.current_scene_id]) { setRoom(next); setEmbedded(true) }
      else setFailed(true)
    } else setFailed(true)
  }
  const teaching = href && new URL(href).port === '3101' && new URLSearchParams(location.search).get('teaching') === '1' &&
    (Object.values(room.cues ?? {}).some(cue => cue.promptVersion === 'heat-4ohm-v2') ||
      room.plans.some(p => p.board?.component === 'guided-board'))
  if (boardPreview && (!teaching || !room.plans.some(p => p.board?.component === 'guided-board'))) {
    return <p className="maic-note">当前课堂没有匹配的板书预览，请核对分配版本。</p>
  }
  if (embedded && teaching) return <OpenMaicTeaching room={room} href={href} path={path} baseUrl={baseUrl} close={close} checkpoint={setRoom} />
  if (embedded && href) return <OpenMaicFrame room={room} href={href} path={path} baseUrl={baseUrl} close={close} />
  return (
    <details className="maic-lesson" open={boardPreview || undefined}>
      <summary>互动课堂 · {plan.scene.title}</summary>
      {room.waitState ? <button disabled={busy || !teaching} onClick={enterNative}>恢复互动课堂</button> :
      <fieldset disabled={busy}>
        <select aria-label="回看讲稿" value={sceneId} disabled={!!conversation}
          onChange={event => send('playback.breakpoint_saved', {
            scene_id: event.target.value, action_index: 0, paused_reason: 'reading',
          })}>
          {plans.map(p => <option key={p.scene.id} value={p.scene.id}>{p.scene.title}</option>)}
        </select>
        <p>{sentences[current]?.text}</p>
        {conversation ? <>
          <label>{conversation.awaiting_answer ? '回答本轮追问' : '记录你的追问'}
            <input value={text} onChange={e => setText(e.target.value)} maxLength={500} />
          </label>
          <button disabled={!text.trim() || conversation.responder_id !== String(binding.student_id)}
            onClick={() => send(conversation.awaiting_answer ? 'follow_up.answer' : 'follow_up.ask',
              { responder_id: binding.student_id, text: text.trim() })}>记录发言</button>
          {conversation.mode === 'discussion' && <button onClick={() => send('discussion.skip')}>跳过讨论</button>}
          <button onClick={() => send('discussion.end')}>结束讨论，返回讲稿</button>
        </> : <>
          <button disabled={current === 0} onClick={() => read(current - 1)}>上一句</button>
          <button disabled={current + 1 >= sentences.length} onClick={() => read(current + 1)}>下一句</button>
          <button onClick={() => send('discussion.start')}>自由讨论</button>
          <button onClick={() => send('interrupt.start')}>插话</button>
          {href && sentences.length > 0 && <button onClick={enterNative}>进入互动课堂</button>}
          <small>互动课堂按讲稿保存断点。练习请返回本页提交。</small>
        </>}
      </fieldset>}
    </details>
  )
}
