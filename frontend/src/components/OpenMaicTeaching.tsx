import { useEffect, useRef, useState } from 'react'
import { requestJson } from '../api/http'
import type { Classroom } from './OpenMaicLesson'

export type TeachingState = {
  waitState?: {
    sceneId: string; action_index: number; resumeToken: string; expiresAt: number
    waitReason: 'prediction' | 'slider' | 'pause' | 'interrupt'
  } | null
  branch?: {
    prediction?: string; correctOption?: string; feedback?: string; answeredChoices?: string[]
    source: string; text: string; draft: string; current_a: number; highlight: string
    showComparison: boolean; completed: boolean; disconnected: boolean
  } | null
}

type Props = {
  room: Classroom; href: string; path: string; baseUrl: string; close: (room?: Classroom) => void
  checkpoint: (room: Classroom) => void
}
type Command = (source: string, text?: string, current?: number) => void
const sourceChoice = 'source-choice-v1'
const nativeChoice = (version: string) => version === 'heat-4ohm-board-v1' || version === sourceChoice
function answered(room: Classroom, cue?: { promptVersion: string; interactionId: string }) {
  return cue?.promptVersion === sourceChoice
    ? room.branch?.answeredChoices?.includes(cue.interactionId)
    : room.branch?.completed
}
const labels = { prediction: '等待预测', slider: '请拖动电流滑块', pause: '已暂停', interrupt: '插话答疑中' }

export function OpenMaicTeaching({ room: initialRoom, href, path, baseUrl, close, checkpoint }: Props) {
  // Keep the iframe and its event queue bound to one mount. The parent retains
  // each accepted snapshot so a fresh mount cannot reuse the initial pause token.
  const [room] = useState(initialRoom)
  const frame = useRef<HTMLIFrameElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const command = useRef<Command>(() => {})
  const [state, setState] = useState(room)
  const [busy, setBusy] = useState(true)
  const [controlsLocked, setControlsLocked] = useState(true)
  const [error, setError] = useState(false)
  const pausedForQuestion = useRef(false)
  const [asking, setAsking] = useState(false)
  const draftTimer = useRef(0)
  const [question, setQuestion] = useState('')
  const [status, setStatus] = useState('正在连接课堂…')
  const key = 'maic-draft:' + room.binding.student_id + ':' + room.binding.lesson_id + ':' + room.binding.course_version
  const [draft, setDraft] = useState(() => sessionStorage.getItem(key) ?? room.branch?.draft ?? '')
  const [url] = useState(() => {
    const target = new URL(href)
    target.searchParams.set('teaching', '1')
    target.searchParams.set('bridge', crypto.randomUUID())
    target.searchParams.set('scene', room.runtime_scenes[room.current_scene_id!])
    const index = room.waitState?.action_index ?? room.restore?.payload.action_index ?? 0
    // The prompt is already on screen when restoring a prediction.
    const cue = room.cues?.[room.current_scene_id!]
    target.searchParams.set('at', String(index === cue?.action_index && (room.waitState || answered(room, cue)) ? index + 1 : index))
    return target
  })

  useEffect(() => {
    const modal = dialog.current!
    modal.showModal()
    let active = true
    let latest = room
    let scene = room.current_scene_id!
    let index = room.waitState?.action_index ?? room.restore?.payload.action_index ?? 0
    let queue = Promise.resolve()
    let pending = 0
    let timer = 0
    let navigating = window.setTimeout(fail, 90000)
    let restoring = true
    function post(kind: string, extra = {}) {
      frame.current?.contentWindow?.postMessage({
        channel: url.searchParams.get('bridge'), course: room.runtime_course_id,
        scene: room.runtime_scenes[scene], kind, ...extra,
      }, url.origin)
    }
    function fail() {
      if (!active) return
      post('hold')
      active = false
      setError(true)
    }
    function enqueue(task: () => Promise<void>, backgroundPlayback = false) {
      if (!active || ++pending > 40) return fail()
      setBusy(true)
      // A speech boundary can arrive between pointerdown and click. Keep pause
      // available during visual playback writes, but serialize the saved anchor.
      if (!backgroundPlayback) setControlsLocked(true)
      queue = queue.then(async () => {
        if (!active) return
        await task()
        if (active && --pending === 0) {
          setState(latest)
          setBusy(false)
          setControlsLocked(false)
        }
      }).catch(fail)
    }
    async function send(type: string, payload: object) {
      if (!active) return
      const next = await requestJson<Classroom>(path, {
        baseUrl, method: 'POST', signal: AbortSignal.timeout(15000),
        body: JSON.stringify({ binding: room.binding, expected_version: room.expected_version,
          classroom_seq: latest.last_classroom_seq + 1, message_id: crypto.randomUUID(), type, payload }),
      })
      if (!active || !next.available || next.gate.locked || next.conversation || next.outcome?.decision !== 'accept' ||
          next.expected_version !== room.expected_version || next.runtime_course_id !== room.runtime_course_id ||
          next.binding.lesson_id !== room.binding.lesson_id || next.binding.student_id !== room.binding.student_id ||
          next.binding.course_id !== room.binding.course_id || next.binding.course_version !== room.binding.course_version ||
          next.runtime_scenes[scene] !== room.runtime_scenes[scene]) throw Error('课堂绑定已变更')
      latest = next
      checkpoint(next)
    }
    function experiment() {
      if (!latest.cues?.[scene] || latest.cues[scene].promptVersion === sourceChoice) return
      const branch = latest.branch
      const reason = latest.waitState?.waitReason
      post('experiment', { current: branch?.current_a ?? 1, lattice: index >= 2,
        voltage: branch?.highlight === '#volts',
        enabled: !!branch?.showComparison && (!reason || reason === 'slider') })
    }
    async function branch(source: string, text?: string, current_a?: number) {
      const wait = latest.waitState
      if (wait && Date.now() >= wait.expiresAt && source !== 'reconnect') {
        await branch('reconnect')
        return
      }
      await send('interaction.branch', { scene_id: scene, action_index: index,
        source, text, current_a, resumeToken: wait?.resumeToken })
      if (!active) return
      clearTimeout(timer)
      if (latest.waitState) {
        post('hold')
        if (source !== 'timeout' && source !== 'disconnect') {
          const token = latest.waitState.resumeToken
          timer = window.setTimeout(() => {
            if (latest.waitState?.resumeToken === token) command.current('timeout')
          }, 60000)
        }
      } else if (wait) {
        const question = latest.cues?.[scene]
        const acknowledged = source === 'resume' && wait.waitReason === 'pause' &&
          question?.promptVersion === sourceChoice && question.action_index === wait.action_index &&
          answered(latest, question)
        if (acknowledged) {
          // Finish the empty prediction step before the player dispatches its answer reveal.
          post('prediction_ack', { progress: (wait.action_index + 1) / 2 })
          post('release', { nextReveal: wait.action_index + 1 })
        } else post('release')
      }
      const cue = latest.cues?.[scene]
      if (cue && nativeChoice(cue.promptVersion)) {
        const wait = latest.waitState
        const isSource = cue.promptVersion === sourceChoice
        const feedback = isSource && wait?.waitReason === 'pause' ? latest.branch?.feedback : undefined
        const review = (feedback || wait?.waitReason === 'slider' && source === 'quick') && latest.branch?.prediction
        if (wait && (wait.waitReason === 'prediction' || review)) {
          post('board_question', { prompt: cue.prompt, options: cue.options, token: wait.resumeToken,
            questionId: isSource ? "source-choice-" + cue.interactionId : undefined, feedback,
            review: review ? review[0] : undefined, correct: review ? latest.branch?.correctOption : undefined })
        } else post('board_question')
      }
      if ((source === 'free' || source === 'quick') && latest.branch?.showComparison || source === 'skip') {
        sessionStorage.removeItem(key)
        setDraft('')
      }
      experiment()
    }
    command.current = (source, text, current) => {
      if (source !== 'draft') clearTimeout(draftTimer.current)
      if (source === 'pause' || source === 'interrupt') post('hold')
      enqueue(async () => {
        const resumeQuestion = source === 'resume' && pausedForQuestion.current
        await branch(source, text, current)
        if (resumeQuestion) {
          pausedForQuestion.current = false
          if (latest.waitState?.waitReason === 'pause') await branch('resume')
        }
      })
    }
    function receive(event: MessageEvent) {
      const d = event.data
      if (!active || event.origin !== url.origin || event.source !== frame.current?.contentWindow ||
          d?.channel !== url.searchParams.get('bridge') || d.course !== room.runtime_course_id) return
      const i = room.plans.findIndex(p => room.runtime_scenes[p.scene.id] === d.scene)
      const plan = room.plans[i]
      if (!plan || !d.scene || d.kind === 'navigation_error') return fail()
      const id = plan.scene.id
      if (d.kind === 'visual_report') {
        const report = d.report
        if (id !== scene || plan.board?.component !== 'visual-plan' ||
            report?.planVersion !== plan.board.planVersion || report.interactionId !== plan.board.interactionId ||
            report.sessionId !== d.channel) return
        console.info('MAIC visual', report)
        if (report.event === 'fallback') fail()
        return
      }
      if (d.kind === 'board_continue') {
        const wait = latest.waitState
        if (id === scene && latest.cues?.[scene]?.promptVersion === sourceChoice &&
            wait?.waitReason === 'pause' && d.token === wait.resumeToken && latest.branch?.feedback)
          command.current('resume')
        return
      }
      if (d.kind === 'board_submit') {
        const cue = latest.cues?.[scene]
        const wait = latest.waitState
        if (id !== scene || !cue || !nativeChoice(cue.promptVersion) ||
            wait?.waitReason !== 'prediction' || d.token !== wait.resumeToken) return
        const choice = cue.options.find(option => option[0] === d.value)
        if (choice) command.current('quick', choice)
        return
      }
      if (d.kind === 'input') {
        if (id === scene && d.name === 'current_a' && [1, 1.5, 2].includes(d.value) && latest.branch?.showComparison)
          command.current('slider', undefined, d.value)
        return
      }
      const action = plan.scene.actions[d.action]
      if (!Number.isInteger(d.action) || !action || !['ready','action','complete','pause'].includes(d.kind)) return fail()
      const cue = room.cues?.[id]
      if (d.kind === 'action' && d.action === cue?.action_index && !answered(latest, cue)) post('hold')
      enqueue(async () => {
        if (id !== scene || (d.kind === 'action' && d.type !== action.type)) throw Error('场景不匹配')
        if (d.kind === 'complete') {
          if (latest.waitState || index !== d.action || d.action !== plan.scene.actions.length - 1) throw Error('动作未完成')
          const next = room.plans[i + 1]
          if (!next) return setStatus('本段讲解结束 · 可继续实验或返回讲稿')
          const target = next.scene.id
          await send('playback.breakpoint_saved', { scene_id: target, runtime_scene_id: room.runtime_scenes[target],
            action_index: 0, paused_reason: 'native' })
          post('advance', { next: latest.runtime_scenes[target] })
          scene = target
          navigating = window.setTimeout(fail, 15000)
          return
        }
        if (d.kind === 'ready') {
          clearTimeout(navigating)
          setStatus(plan.scene.title)
          if (plan.board?.component === 'visual-plan') {
            const progress = restoring ? plan.scene.actions.slice(0, index + (index ? 1 : 0))
              .filter(a => a.type === 'widget_reveal').length : 0
            post('visual_init', { planVersion: plan.board.planVersion, interactionId: plan.board.interactionId,
              progress, paused: Boolean(latest.waitState) })
          }
          if (restoring) {
            restoring = false
            if (plan.board?.component === 'guided-board' && index > 0) {
              const targets = plan.evidence.action.targets ?? []
              const revealed = new Set<string>()
              for (const action of plan.scene.actions.slice(0, index)) {
                if (action.type !== 'widget_reveal' || !action.target) continue
                for (const part of targets) {
                  if (part === action.target || (action.target.startsWith('#line-') &&
                    part.startsWith('#part-' + action.target.slice(6) + '-'))) {
                    if (part.startsWith('#part-')) revealed.add(part)
                  }
                }
              }
              post('board_restore', { progress: revealed.size })
            }
            if (latest.waitState) {
              post('hold')
              await branch(latest.branch?.disconnected ? 'reconnect' : 'refresh')
            }
            experiment()
            return
          }
        }
        if (latest.waitState) throw Error('正在等待')
        index = d.action
        if (d.kind === 'pause') return branch('pause')
        const cursor = { scene_id: scene, runtime_scene_id: d.scene, action_index: index }
        if (d.kind === 'action') {
          await send('playback.action_executed', { ...cursor, action_type: action.type })
          if (action.type === 'speech') setStatus(plan.scene.title)
        }
        if (action.type === 'speech' || d.kind === 'ready') {
          await send('playback.breakpoint_saved', { ...cursor, paused_reason: 'native' })
          if (d.kind === 'action' && index === cue?.action_index && !answered(latest, cue)) await branch('wait')
        }
      }, d.kind === 'action' && plan.board?.component === 'visual-plan' && d.action !== cue?.action_index)
    }
    window.addEventListener('message', receive)
    window.addEventListener('offline', fail)
    return () => {
      active = false
      clearTimeout(draftTimer.current)
      clearTimeout(timer)
      clearTimeout(navigating)
      window.removeEventListener('message', receive)
      window.removeEventListener('offline', fail)
      modal.close()
    }
  }, [baseUrl, checkpoint, key, path, room, url])

  const wait = state.waitState
  const reason = wait?.waitReason
  const cue = wait && state.cues?.[wait.sceneId]
  return <dialog ref={dialog} className="maic-frame teaching" aria-label="连贯互动课堂" onCancel={e => e.preventDefault()}>
    <header>
      <span role="status">{error ? '课堂已暂停，草稿已保留。请重新连接并核对上次断点。' : reason ? labels[reason] : status}</span>
      {error ? <button onClick={() => location.reload()}>重新连接</button> : <>
        {!reason && <button disabled={controlsLocked} onClick={() => command.current('pause')}>暂停</button>}
        {reason !== 'interrupt' && <button disabled={controlsLocked || asking} onClick={() => {
          pausedForQuestion.current = !wait
          if (!wait) command.current('pause')
          setAsking(true)
        }}>插话</button>}
        {(reason === 'pause' || reason === 'interrupt') && !asking && !(reason === 'pause' && state.branch?.feedback) &&
          <button disabled={busy} onClick={() => command.current('resume')}>继续讲解</button>}
        <button disabled={busy} onClick={() => close(state)}>返回讲稿</button>
      </>}
    </header>
    {!error && <iframe ref={frame} title="OpenMAIC" src={url.href} sandbox="allow-same-origin allow-scripts allow-forms" />}
    {!error && (asking || state.branch) && <section className="teaching-feedback">
      <p aria-live="polite">{state.branch?.text}</p>
      {asking ? <form onSubmit={e => {
        e.preventDefault()
        command.current('interrupt', question)
        setQuestion('')
        setAsking(false)
      }}>
        <input aria-label="我的问题" value={question} maxLength={500} onChange={e => setQuestion(e.target.value)} />
        <button disabled={busy || !question.trim()}>提出问题</button>
        <button type="button" disabled={busy} onClick={() => {
          if (pausedForQuestion.current) command.current('resume')
          setAsking(false)
        }}>取消</button>
      </form> : <>
        {reason === 'prediction' && cue && !nativeChoice(cue.promptVersion) && <>
          <div>思路提示 {cue.options.map(option =>
            <button key={option} disabled={busy} onClick={() => command.current('quick', option)}>{option}</button>)}</div>
          <form onSubmit={e => { e.preventDefault(); clearTimeout(draftTimer.current); command.current('free', draft) }}>
            <input aria-label="自由回答" placeholder="写下你的预测，或告诉老师哪一步不明白" maxLength={500}
              value={draft} onChange={e => {
                const text = e.target.value
                setDraft(text)
                sessionStorage.setItem(key, text)
                clearTimeout(draftTimer.current)
                draftTimer.current = window.setTimeout(() => command.current('draft', text), 450)
              }} />
            <button disabled={busy || !draft.trim()}>发送预测</button>
          </form>
        </>}
        {cue?.promptVersion !== sourceChoice && (reason === 'prediction' || reason === 'slider') &&
          <button disabled={busy} onClick={() => command.current('skip')}>跳过可选实验</button>}
      </>}
    </section>}
  </dialog>
}
