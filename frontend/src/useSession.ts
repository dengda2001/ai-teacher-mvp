import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import type { Action, AppState, StepEvent } from './types'

const SID_KEY = 'ait_sid'
const LAST_KEY = 'ait_last'

function loadLast(): Action | null {
  try {
    const raw = localStorage.getItem(LAST_KEY)
    return raw ? (JSON.parse(raw) as Action) : null
  } catch {
    return null
  }
}

export function useSession() {
  const [sid, setSid] = useState<string>(() => localStorage.getItem(SID_KEY) || '')
  const [action, setAction] = useState<Action | null>(null)
  const [state, setState] = useState<AppState | null>(null)
  const [trace, setTrace] = useState<Array<Record<string, unknown>>>([])
  const [error, setError] = useState<string>('')
  const booted = useRef(false)

  const refreshState = useCallback(async (id: string) => {
    try {
      setState(await api.state(id))
    } catch {
      /* session may be gone; keep previous sidebar */
    }
  }, [])

  const refreshTrace = useCallback(async () => {
    try {
      setTrace(await api.trace(40))
    } catch {
      /* trace is best-effort */
    }
  }, [])

  const ensureSid = useCallback(async (): Promise<string> => {
    const current = sid || localStorage.getItem(SID_KEY) || ''
    if (current) return current
    const s = await api.session()
    localStorage.setItem(SID_KEY, s.sid)
    setSid(s.sid)
    return s.sid
  }, [sid])

  useEffect(() => {
    if (booted.current) return
    booted.current = true
    void (async () => {
      try {
        const id = await ensureSid()
        await refreshState(id)
        await refreshTrace()
        setAction(loadLast())
      } catch (e) {
        setError(errMsg(e))
      }
    })()
  }, [ensureSid, refreshState, refreshTrace])

  const send = useCallback(
    async (event: StepEvent): Promise<Action | null> => {
      setError('')
      try {
        const id = await ensureSid()
        const a = await api.step(id, event)
        setAction(a)
        if (a.type === 'done') localStorage.removeItem(LAST_KEY)
        else localStorage.setItem(LAST_KEY, JSON.stringify(a))
        await refreshState(id)
        await refreshTrace()
        return a
      } catch (e) {
        setError(errMsg(e))
        return null
      }
    },
    [ensureSid, refreshState, refreshTrace],
  )

  const restart = useCallback(async () => {
    setError('')
    try {
      const s = await api.reset()
      localStorage.setItem(SID_KEY, s.sid)
      localStorage.removeItem(LAST_KEY)
      setSid(s.sid)
      setAction(null)
      await refreshState(s.sid)
      await refreshTrace()
    } catch (e) {
      setError(errMsg(e))
    }
  }, [refreshState, refreshTrace])

  const show = useCallback((a: Action) => {
    setAction(a)
    localStorage.setItem(LAST_KEY, JSON.stringify(a))
  }, [])

  return { sid, action, state, trace, error, send, restart, show }
}

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}
