import { useEffect, useRef, useState } from 'react'
import type { ReportAttempt, ReportStatus, TeacherReport, TeacherRoster } from '../api/contract'
import { demoReport, demoRoster } from '../api/teacherDemo'
import './teacherReport.css'

const demo = new URLSearchParams(location.search).get('mock') === '1'
const statusLabel: Record<ReportStatus, string> = {
  independent: '独立答对', assisted: '受助答对', repeat: '重做答对', unknown: '答对 · 帮助情况未知',
  pending: '待判', explained: '已讲解 · 未测', untested: '未测', partial: '部分正确',
  incorrect: '答错', review: '复习答对', hint: '提示后答对', question: '提问后答对',
}
const helpLabel = {
  independent: '独立作答', hint: '用过提示', question: '提问后作答', repeat: '重做',
  review: '复习', unknown: '帮助情况未知',
}
const verdictLabel = {
  correct: '正确', incorrect: '错误', partial: '部分正确', needs_judge: '待判', error: '待判', not_graded: '未判分',
}
const causeLabel = {
  concept: '概念理解', formula: '公式选择', calculation: '运算过程', unit: '单位换算', reading: '审题', unknown: '依据不足',
}

async function request<T>(path: string, token: string, signal: AbortSignal): Promise<T> {
  const response = await fetch('/api/teacher/' + path, {
    signal, credentials: 'omit', cache: 'no-store', redirect: 'error',
    headers: { Authorization: 'Bearer ' + token },
  })
  if (!response.ok) throw new Error([401, 403].includes(response.status) ? 'denied' : 'error')
  return response.json()
}

function Attempt({ item }: { item: ReportAttempt }) {
  const cause = item.diagnosis
  return (
    <article>
      <small>
        {new Date(item.at_ms).toLocaleDateString('zh-CN')} · 课次 {item.lesson_id} ·
        {item.support === 'review' ? ' 复习' : ' 练习 · ' + helpLabel[item.support]} · 第 {item.attempt} 次 ·
        {' '}{item.awaiting_review ? '待复核' : verdictLabel[item.verdict]}
      </small>
      <h4>原题 · {item.question_id}</h4>
      <p>{item.stem}</p>
      <h4>学生原答</h4>
      {item.fields?.length ? (
        <>
          {item.fields.map((f, i) => <p key={i}>{f.label}　<strong>{f.value || '未填'}</strong></p>)}
          <details><summary>查看原始输入</summary><p>{item.submitted}</p></details>
        </>
      ) : <p>{item.submitted || '未记录原答'}</p>}
      {cause && (
        <div className="tr-cause">
          <strong>错因候选 · {causeLabel[cause.category]}</strong>
          <p>{cause.source === 'clarification' ? '学生补充' : '原答摘录'}「{cause.evidence}」</p>
          <small>{cause.status === 'revised' ? '补充后修订' : cause.status === 'discussed' ? '已讨论' : '待核对'} · 尚未确认</small>
        </div>
      )}
    </article>
  )
}

function Results({ report }: { report: TeacherReport }) {
  const { totals, points } = report
  const metrics = [
    ['独立答对', totals.independent ?? 0], ['受助答对', totals.assisted ?? 0],
    ['答错', totals.incorrect ?? 0], ['部分正确', totals.partial ?? 0], ['待判与复核', totals.pending ?? 0],
  ] as const
  const [filter, setFilter] = useState('all')
  const visible = points.filter(point => filter === 'all' || point.attempts.some(item =>
    filter === 'wrong' ? ['incorrect', 'partial'].includes(item.verdict)
      : ['needs_judge', 'error', 'not_graded'].includes(item.verdict),
  ))
  return (
    <>
      <div className="tr-metrics">
        {metrics.map(([title, value]) => <div key={title}><strong>{value}</strong>{title}</div>)}
      </div>
      <p className="tr-note">本章累计作答次数，含复习。另有重做答对 {totals.repeat ?? 0} 次、复习答对 {totals.review ?? 0} 次、帮助情况未知的答对 {totals.unknown ?? 0} 次。</p>
      {!points.some(p => p.attempts.length) && <p>本章暂无作答记录。</p>}
      <div className="tr-heading">
        <h2>知识点与原答</h2>
        <select aria-label="筛选作答记录" value={filter} onChange={event => setFilter(event.target.value)}>
          <option value="all">全部知识点</option>
          <option value="wrong">有错题或部分正确</option>
          <option value="pending">有待判或待复核</option>
        </select>
      </div>
      <p className="tr-note">标签显示最近一次结果。展开可查看历次作答，最新记录在前。</p>
      {!visible.length && <p>暂无符合条件的知识点。</p>}
      {visible.map((point, index) => {
        const latest = point.attempts.at(-1)
        return (
          <section className="tr-point" key={point.id}>
            <div className="tr-heading">
              <h3>{index + 1}. {point.title}</h3>
              <span data-state={point.status}>{latest?.awaiting_review ? '待复核' : statusLabel[point.status]}</span>
            </div>
            {point.explanation_only && <small>本知识点仅安排讲解</small>}
            <p>{point.suggestion}</p>
            {point.attempts.length > 0 && (
              <details>
                <summary>查看原题与原答 · {point.attempts.length} 次</summary>
                {point.attempts.slice().reverse().map((item, i) => <Attempt key={i} item={item} />)}
              </details>
            )}
          </section>
        )
      })}
    </>
  )
}

function Selection({ roster, token, exit }: { roster: TeacherRoster; token: string; exit: () => void }) {
  const [student, setStudent] = useState(roster.students[0]?.id ?? '')
  const [chapter, setChapter] = useState(roster.chapters[0]?.id ?? '')
  const [report, setReport] = useState<TeacherReport | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!student || !chapter || demo) return
    const abort = new AbortController()
    const path = `students/${encodeURIComponent(student)}/report?chapter_id=${encodeURIComponent(chapter)}`
    request<TeacherReport>(path, token, abort.signal).then(data => {
      if (!abort.signal.aborted) setReport(data)
    }).catch(error => {
      if (abort.signal.aborted) return
      if (error.message === 'denied') exit()
      else setFailed(true)
    })
    return () => abort.abort()
  }, [student, chapter, token, exit])

  function clear() {
    setReport(null)
    setFailed(false)
  }
  const active = demo ? demoReport(student, chapter)
    : report?.student_id === student && report.chapter_id === chapter ? report : null
  return (
    <>
      <div className="tr-heading">
        <h1>单生学情报告</h1>
        <button type="button" className="btn secondary" onClick={exit}>退出</button>
      </div>
      {!student || !chapter ? <p>暂无已授权的学生或可查看的章节。</p> : (
        <>
          <div className="tr-select">
            <label>学生<select value={student} onChange={e => { clear(); setStudent(e.target.value) }}>
              {roster.students.map(s => <option key={s.id} value={s.id}>{s.display_name} · {s.id}</option>)}
            </select></label>
            <label>章节<select value={chapter} onChange={e => { clear(); setChapter(e.target.value) }}>
              {roster.chapters.map(c => <option key={c.id} value={c.id}>{c.subject} · {c.title}</option>)}
            </select></label>
          </div>
          {active ? <Results key={student + '/' + chapter} report={active} />
            : <p role="status">{failed ? '读取失败，请重新选择章节或退出后重试。' : '正在读取报告…'}</p>}
        </>
      )}
    </>
  )
}

export default function TeacherPage() {
  const [session, setSession] = useState<{ roster: TeacherRoster; token: string } | null>(
    demo ? { roster: demoRoster, token: '' } : null,
  )
  const [message, setMessage] = useState('')
  const pending = useRef<AbortController | null>(null)
  function exit() {
    pending.current?.abort()
    setSession(null)
    setMessage('')
  }
  useEffect(() => {
    document.title = '教师查看 · 单生学情报告'
    window.addEventListener('pagehide', exit)
    return () => window.removeEventListener('pagehide', exit)
  }, [])

  async function login(form: HTMLFormElement) {
    const token = String(new FormData(form).get('token') ?? '').trim()
    form.reset()
    pending.current?.abort()
    const abort = new AbortController()
    pending.current = abort
    setMessage('正在验证…')
    try {
      const roster = await request<TeacherRoster>('roster', token, abort.signal)
      if (!abort.signal.aborted) setSession({ roster, token })
    } catch {
      if (!abort.signal.aborted) setMessage('无法查看，请核对教师访问凭据和授权配置。')
    }
  }

  return (
    <main className="teacher-report">
      <div className="tr-body">
        <div className="tr-kicker">AI Teacher　/　{demo ? '模拟报告 · 虚构数据' : '教师专用'}</div>
        {session ? <Selection {...session} exit={exit} /> : demo ? (
          <button type="button" className="btn primary" onClick={() => setSession({ roster: demoRoster, token: '' })}>打开模拟报告</button>
        ) : (
          <form onSubmit={e => { e.preventDefault(); void login(e.currentTarget) }} autoComplete="off">
            <h1>查看单生学情报告</h1>
            <p>验证后选择已授权的学生和章节。查看完毕请退出。</p>
            <label>教师访问凭据<input type="password" autoComplete="off" name="token" required /></label>
            <button type="submit" className="btn primary">查看授权名单</button>
            <p role="status">{message}</p>
          </form>
        )}
      </div>
    </main>
  )
}
