import { useEffect, useState } from 'react'
import type { LessonController } from '../state/useLessonController'
import type { ChapterSummary, OpenLessonRequest } from '../api/contract'
import { requestJson } from '../api/http'
import { LessonAction } from './LessonAction'

type Assignment = NonNullable<OpenLessonRequest['assignment']> & {
  subject: string
  course_title: string
  title: string
  completed: boolean
  chapter_id: string | null
}
type Catalog = { available: boolean; assignments: Assignment[] }
type Reading = {
  plans: { title: string; scene: { actions: { type: string; text?: string }[] } }[]
  questions: { id: string; stem: string }[]
}
type Open = LessonController['openLesson']
const baseUrl = String(import.meta.env.VITE_API_BASE ?? '').replace(/\/+$/, '')

export function ChapterAction({ chapter, busy, onOpen }: {
  chapter: ChapterSummary; busy: boolean; onOpen: Open
}) {
  if (chapter.next) return <LessonAction next={chapter.next} busy={busy}
    onOpen={mode => onOpen(chapter.chapter_id, mode)} />
  if (chapter.status === 'completed' || chapter.status === 'review') {
    return <span>{chapter.status === 'completed' ? '已完成' : '待复习'}</span>
  }
  const active = chapter.status === 'active'
  return <button type="button" className="btn primary" disabled={busy}
    onClick={() => onOpen(chapter.chapter_id, active ? 'resume' : undefined)}>
    {active ? '继续学习（免费）' : '开始学习'}
  </button>
}

function PublishedLesson({ query }: { query: string }) {
  const [reading, setReading] = useState<Reading>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const abort = new AbortController()
    requestJson<Reading>('/api/my-courses/lesson?' + query, { baseUrl, signal: abort.signal })
      .then(value => { if (!abort.signal.aborted) setReading(value) })
      .catch(() => { if (!abort.signal.aborted) setFailed(true) })
    return () => abort.abort()
  }, [query])
  if (failed) return <p role="alert">无法读取讲义，请刷新课程确认分配状态。</p>
  if (!reading) return <p role="status">正在读取讲义…</p>
  return <div className="course-reading">
    {reading.plans.map((plan, i) => <section key={i}>
      <h3>{plan.title}</h3>
      {plan.scene.actions.map((action, j) => action.type === 'speech' && action.text
        ? <p key={j}>{action.text}</p> : null)}
    </section>)}
    {reading.questions.length > 0 && <h3>自测题 · 仅供阅读</h3>}
    {reading.questions.map(q => <p key={q.id}>{q.stem}</p>)}
  </div>
}

export function MyCourses({ chapters, busy, onOpen }: {
  chapters: ChapterSummary[] | null; busy: boolean; onOpen: Open
}) {
  const [catalog, setCatalog] = useState<Catalog>()
  const [request, setRequest] = useState(0)
  const [expanded, setExpanded] = useState('')
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    const abort = new AbortController()
    setLoading(true)
    requestJson<Catalog>('/api/my-courses', { baseUrl, signal: abort.signal, cache: 'no-store' })
      .then(value => {
        if (!abort.signal.aborted) {
          setCatalog(value)
          setFailed(false)
        }
      })
      .catch(() => { if (!abort.signal.aborted) setFailed(true) })
      .finally(() => { if (!abort.signal.aborted) setLoading(false) })
    return () => abort.abort()
  }, [request])
  if (!catalog?.available && !failed) return null
  const rows = failed ? [] : catalog?.assignments ?? []
  return <section className="screen-card my-courses" aria-label="我的课程">
    <div className="course-heading">
      <div>
        <div className="eyebrow">教师分配</div>
        <h2 className="screen-title">我的课程</h2>
      </div>
      <button className="btn ghost" disabled={busy || loading} onClick={() => {
        setExpanded('')
        setRequest(request + 1)
      }}>{loading ? '正在刷新…' : '刷新课程'}</button>
    </div>
    {failed ? <p role="alert">分配清单加载失败，请刷新课程。</p>
      : !rows.length ? <p role="status">老师暂时没有分配知识点。</p>
      : <p className="screen-lead">已完成 {rows.filter(r => r.completed).length} / {rows.length} 个知识点</p>}
    {rows.map(item => {
      const { course, revision, chapter, kp } = item
      const query = new URLSearchParams({ course, revision, chapter, kp }).toString()
      const entry = chapters?.find(c => c.chapter_id === item.chapter_id)
      return <article className="assigned-kp" key={query}>
        <div className="chapter-row">
          <div>
            <small>{item.subject} · {item.course_title} · {chapter.split('/').at(-1)?.replace(/\.html?$/i, '')}</small>
            <h2>{item.title} {item.completed && <span className="course-done">已完成</span>}</h2>
          </div>
          {item.chapter_id ? entry
            ? <ChapterAction chapter={entry} busy={busy || loading}
              onOpen={(id, mode) => onOpen(id, mode, { course, revision, chapter, kp })} />
            : <span>{chapters ? '暂不可开课' : '正在读取章节…'}</span>
            : <button className="btn secondary" disabled={busy || loading} aria-expanded={expanded === query}
              onClick={() => setExpanded(expanded === query ? '' : query)}>
              {expanded === query ? '收起讲义' : '查看讲义'}
            </button>}
        </div>
        {expanded === query && <PublishedLesson query={query} />}
      </article>
    })}
    {rows.some(row => row.chapter_id) && <p className="screen-note">新课开始时扣除课时，继续已有课堂不重复扣费。</p>}
  </section>
}
