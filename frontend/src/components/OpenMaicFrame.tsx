import { useEffect, useRef, useState } from 'react'
import { requestJson } from '../api/http'
import type { Classroom } from './OpenMaicLesson'

interface Props {
  room: Classroom
  href: string
  path: string
  baseUrl: string
  close: (room?: Classroom) => void
}

export function OpenMaicFrame({ room, href, path, baseUrl, close }: Props) {
  const frame = useRef<HTMLIFrameElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const [url] = useState(() => {
    const target = new URL(href)
    target.searchParams.set('bridge', crypto.randomUUID())
    target.searchParams.set('scene', room.runtime_scenes[room.current_scene_id!])
    target.searchParams.set('at', String(room.restore?.payload.action_index ?? 0))
    return target
  })
  const [status, setStatus] = useState('正在连接课堂…')
  const [saving, setSaving] = useState(true)
  const latest = useRef(room)

  useEffect(() => {
    const modal = dialog.current!
    modal.showModal()
    let active = true
    let pending = 0
    let queue = Promise.resolve()
    const fail = () => {
      if (!active) return
      active = false
      close()
    }
    const timeout = window.setTimeout(fail, 90000)
    async function send(type: string, payload: object) {
      if (!active) return
      const next = await requestJson<Classroom>(path, {
        baseUrl, method: 'POST', signal: AbortSignal.timeout(15000),
        body: JSON.stringify({
          binding: room.binding, expected_version: room.expected_version,
          classroom_seq: latest.current.last_classroom_seq + 1, message_id: crypto.randomUUID(),
          type, payload,
        }),
      })
      if (!next.available || next.gate.locked || next.conversation || next.outcome?.decision !== 'accept' ||
          next.runtime_course_id !== room.runtime_course_id || next.expected_version !== room.expected_version ||
          next.binding.lesson_id !== room.binding.lesson_id || next.binding.course_version !== room.binding.course_version) {
        throw Error('课堂绑定已变更')
      }
      latest.current = next
    }
    function receive(event: MessageEvent) {
      if (!active || event.origin !== url.origin || !event.source || event.source !== frame.current?.contentWindow) return
      const data = event.data
      if (!data || data.channel !== url.searchParams.get('bridge') || data.course !== room.runtime_course_id) return
      const plan = room.plans.find(p => room.runtime_scenes[p.scene.id] === data.scene)
      if (!plan || !data.scene || pending >= 40) return fail()
      const identity = { scene_id: plan.scene.id, runtime_scene_id: data.scene }
      const action = plan.scene.actions[data.action]
      const input = data.kind === 'input'
      const reply = data.kind === 'cue_user'
      const cue = latest.current.cues?.[plan.scene.id]
      const post = (kind: string) => frame.current?.contentWindow?.postMessage({
        kind, cue, channel: data.channel, scene: data.scene, course: data.course,
      }, url.origin)
      if (reply) {
        if (!cue || cue.interactionId !== data.interactionId || cue.action_index !== data.action ||
            typeof data.text !== 'string' || data.text.length > 500) return fail()
      } else if (input) {
        const control = plan.evidence.action.variables?.find(v => v.name === data.name)
        if (!control || !Number.isFinite(data.value) || data.value < control.min || data.value > control.max) return
      } else if (!Number.isInteger(data.action) || !action || !['action', 'ready', 'restart'].includes(data.kind) ||
                 (data.kind === 'action' && data.type !== action.type)) return fail()
      if (data.kind === 'ready' || data.kind === 'restart') clearTimeout(timeout)
      setSaving(true)
      pending++
      queue = queue.then(async () => {
        if (!active) return
        if (reply && cue) {
          const { lessonSessionId, sceneId, anchorId, promptVersion, interactionId, action_index } = cue
          await send('interaction.cue_user', { ...identity, lessonSessionId, sceneId, anchorId,
            promptVersion, interactionId, action_index, source: data.source, text: data.text })
          if (active && data.source !== 'draft') post('cue_saved')
        } else if (input) {
          await send('interaction.widget_changed', {
            ...identity, widget_action: 'widget_setState', variables: { [data.name]: data.value },
          })
        } else {
          const cursor = { ...identity, action_index: data.action }
          if (data.kind === 'action') {
            await send('playback.action_executed', { ...cursor, action_type: action.type })
          }
          if (data.kind !== 'action' || action.type === 'speech') {
            await send('playback.breakpoint_saved', { ...cursor, paused_reason: 'native' })
            if (active && data.kind === 'action' && cue && cue.action_index === data.action && !cue.closed) {
              post('cue_user')
            }
            if (active) setStatus(data.kind === 'restart' ? '互动状态无法跳转，已回到本段开头' :
              plan.scene.title + ' · 动作 ' + (data.action + 1))
          }
        }
        if (--pending === 0 && active) setSaving(false)
      }).catch(fail)
    }
    window.addEventListener('message', receive)
    return () => {
      active = false
      clearTimeout(timeout)
      window.removeEventListener('message', receive)
      modal.close()
    }
  }, [room, url, path, baseUrl, close])

  return <dialog className="maic-frame" ref={dialog} aria-label="原生互动课堂" onCancel={event => event.preventDefault()}>
    <header><span role="status">{status}</span>
      <button onClick={() => close(latest.current)} disabled={saving}>返回讲稿</button>
      {saving && <button onClick={() => close()}>断开</button>}
    </header>
    <iframe ref={frame} title="OpenMAIC" src={url.href} sandbox="allow-same-origin allow-scripts allow-forms" />
  </dialog>
}
