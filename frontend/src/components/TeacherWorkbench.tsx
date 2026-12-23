import { useCallback, useEffect, useRef, useState } from 'react'
import type { TeacherRoster } from '../api/contract'
import { demoRoster } from '../api/teacherDemo'
import { TeacherApiError, createTeacherApi, type TeacherApi } from '../api/teacherApi'
import { TeacherAi } from './TeacherAi'
import { TeacherAudit } from './TeacherAudit'
import { TeacherContent } from './TeacherContent'
import { TeacherReportView } from './TeacherReport'
import { TeacherStudents } from './TeacherStudents'
import './teacherReport.css'

type Tab = 'audit' | 'students' | 'content' | 'ai'

const TABS: { id: Tab; label: string }[] = [
  { id: 'audit', label: '题目审核' },
  { id: 'students', label: '学生' },
  { id: 'content', label: '内容库' },
  { id: 'ai', label: 'AI 出题（规划中）' },
]

function isTab(value: string | null): value is Tab {
  return value === 'audit' || value === 'students' || value === 'content' || value === 'ai'
}

const demo = new URLSearchParams(location.search).get('mock') === '1'

export default function TeacherWorkbench() {
  const [initialTab] = useState<Tab>(() => {
    const value = new URLSearchParams(location.search).get('tab')
    return isTab(value) ? value : 'audit'
  })
  const [session, setSession] = useState<{ api: TeacherApi; roster: TeacherRoster } | null>(null)
  const [tab, setTab] = useState<Tab>(initialTab)
  const [pendingCount, setPendingCount] = useState<number | null>(null)
  const [reportStudent, setReportStudent] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const pending = useRef<AbortController | null>(null)

  const handleAuthError = useCallback(() => {
    pending.current?.abort()
    setSession(null)
    setPendingCount(null)
    setReportStudent(null)
    setMessage('授权已失效或无权访问，请重新验证教师凭据。')
  }, [])

  const exit = useCallback(() => {
    pending.current?.abort()
    setSession(null)
    setPendingCount(null)
    setReportStudent(null)
    setMessage('')
  }, [])

  useEffect(() => {
    document.title = '教师工作台 · 题目审核与学生'
    const onHide = () => {
      pending.current?.abort()
      setSession(null)
      setPendingCount(null)
      setReportStudent(null)
      setMessage('')
    }
    window.addEventListener('pagehide', onHide)
    return () => {
      window.removeEventListener('pagehide', onHide)
      pending.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!session) return
    const abort = new AbortController()
    session.api.getAuditQueue(null, abort.signal).then(data => {
      if (!abort.signal.aborted) setPendingCount(data.counts.pending_review)
    }).catch(err => {
      if (abort.signal.aborted) return
      if (err instanceof TeacherApiError && (err.status === 401 || err.status === 403)) {
        handleAuthError()
      }
    })
    return () => abort.abort()
  }, [session, handleAuthError])

  async function login(form: HTMLFormElement) {
    const token = String(new FormData(form).get('token') ?? '').trim()
    form.reset()
    pending.current?.abort()
    const abort = new AbortController()
    pending.current = abort
    setMessage('正在验证…')
    try {
      const api = createTeacherApi(token, false)
      const roster = await api.getRoster(abort.signal)
      if (abort.signal.aborted) return
      setSession({ api, roster })
      setTab(initialTab)
      setMessage('')
    } catch {
      if (!abort.signal.aborted) {
        setMessage('无法进入工作台，请核对教师访问凭据和授权配置。')
      }
    }
  }

  function changeTab(next: Tab) {
    setTab(next)
    setReportStudent(null)
    const url = new URL(location.href)
    if (next === 'audit') url.searchParams.delete('tab')
    else url.searchParams.set('tab', next)
    history.replaceState(null, '', url)
  }

  return (
    <main className="teacher-report">
      {!session ? (
        <div className="tr-body">
          <div className="tr-kicker">AI Teacher　/　{demo ? '模拟工作台 · 虚构数据' : '教师专用'}</div>
          {demo ? (
            <>
              <h1>教师工作台</h1>
              <p className="tw-intro">模拟模式展示题目审核、学生、内容库与 AI 出题入口，不使用真实学生数据。</p>
              <button
                type="button"
                className="btn primary"
                onClick={() => {
                  setSession({ api: createTeacherApi('', true), roster: demoRoster })
                  setMessage('')
                }}
              >
                打开模拟工作台
              </button>
            </>
          ) : (
            <form onSubmit={event => { event.preventDefault(); void login(event.currentTarget) }} autoComplete="off">
              <h1>教师工作台</h1>
              <p>验证后进入题目审核、学生、内容库与 AI 出题入口。凭据只保存在当前页面内存，查看完毕请退出。</p>
              <label>教师访问凭据<input type="password" autoComplete="off" name="token" required /></label>
              <button type="submit" className="btn primary">进入工作台</button>
              <p role="status">{message}</p>
            </form>
          )}
          {demo && <p role="status">{message}</p>}
        </div>
      ) : (
        <div className="tw-shell">
          <header className="tw-topbar">
            <div className="tw-brand">
              <span className="tw-kicker">AI Teacher / 教师工作台</span>
              <span className="tw-mode">{demo ? '模拟数据 · 虚构' : '教师专用 · 只读与审核写回'}</span>
            </div>
            <button type="button" className="btn secondary" onClick={exit}>退出</button>
          </header>
          <div className="tw-layout">
            <nav className="tw-nav" aria-label="教师工作台导航">
              {TABS.map(item => (
                <button
                  type="button"
                  key={item.id}
                  className={`tw-nav-item${tab === item.id ? ' active' : ''}`}
                  aria-current={tab === item.id ? 'page' : undefined}
                  onClick={() => changeTab(item.id)}
                >
                  <span>{item.label}</span>
                  {item.id === 'audit' && pendingCount !== null && (
                    <span className="tw-nav-badge">{pendingCount}</span>
                  )}
                </button>
              ))}
            </nav>
            <section className="tw-main">
              {tab === 'audit' && (
                <TeacherAudit
                  api={session.api}
                  demo={demo}
                  onPendingCount={setPendingCount}
                  onAuthError={handleAuthError}
                />
              )}
              {tab === 'students' && (
                reportStudent ? (
                  <div className="tw-report">
                    <TeacherReportView
                      api={session.api}
                      roster={session.roster}
                      demo={demo}
                      initialStudent={reportStudent}
                      initialChapter={session.roster.chapters[0]?.id ?? ''}
                      onBack={() => setReportStudent(null)}
                      onAuthError={handleAuthError}
                    />
                  </div>
                ) : (
                  <TeacherStudents
                    api={session.api}
                    demo={demo}
                    onOpenReport={studentId => setReportStudent(studentId)}
                    onAuthError={handleAuthError}
                  />
                )
              )}
              {tab === 'content' && (
                <TeacherContent api={session.api} demo={demo} onAuthError={handleAuthError} />
              )}
              {tab === 'ai' && <TeacherAi api={session.api} demo={demo} />}
            </section>
          </div>
        </div>
      )}
    </main>
  )
}
