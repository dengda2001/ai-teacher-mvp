import { useEffect, useState } from 'react'
import type { TeacherStudentsResponse } from '../api/contract'
import { TeacherApiError, type TeacherApi } from '../api/teacherApi'

interface Props {
  api: TeacherApi
  demo: boolean
  onOpenReport: (studentId: string) => void
  onAuthError: () => void
}

export function TeacherStudents({ api, demo, onOpenReport, onAuthError }: Props) {
  const [data, setData] = useState<TeacherStudentsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const abort = new AbortController()
    api.getStudents(abort.signal).then(result => {
      if (abort.signal.aborted) return
      setData(result)
      setLoading(false)
    }).catch(err => {
      if (abort.signal.aborted) return
      setLoading(false)
      if (err instanceof TeacherApiError && (err.status === 401 || err.status === 403)) {
        onAuthError()
        return
      }
      if (err instanceof DOMException && err.name === 'AbortError') return
      setError(err instanceof Error ? err.message : '读取学生列表失败。')
    })
    return () => abort.abort()
  }, [api, onAuthError, reload])

  return (
    <div className="tw-page">
      <div className="tw-page-head">
        <div>
          <div className="tw-eyebrow">学生</div>
          <h1>授权学生</h1>
          <p className="tw-muted">只列出当前凭据授权且在用的学生。点击进入现有单生学情报告；改判学生作答不在本页范围。</p>
        </div>
      </div>
      {loading && !data && <p role="status" className="tw-status-line">正在读取学生列表…</p>}
      {error && (
        <div className="tw-error-box" role="alert">
          <p>{error}</p>
          <button
            type="button"
            className="btn secondary"
            onClick={() => { setLoading(true); setError(''); setReload(value => value + 1) }}
          >
            重试
          </button>
        </div>
      )}
      {data && data.students.length === 0 && (
        <div className="tw-empty">
          <strong>暂无已授权学生</strong>
          <p>请在服务端配置 AIT_REPORT_STUDENT_IDS 并确认学生账号在同机构且在用。</p>
        </div>
      )}
      {data && data.students.length > 0 && (
        <div className="tw-student-list">
          {data.students.map(student => (
            <button
              type="button"
              className="tw-student-row"
              key={student.id}
              onClick={() => onOpenReport(student.id)}
            >
              <div>
                <strong>{student.display_name}</strong>
                <span className="tw-muted"> · 学生 #{student.id}</span>
              </div>
              <div className="tw-student-counts">
                <span className="tw-status" data-review-status={student.pending_count > 0 ? 'pending_review' : 'approved'}>
                  待判/待复核 {student.pending_count}
                </span>
                {student.awaiting_review_count > 0 && (
                  <span className="tw-chip">其中待复核 {student.awaiting_review_count}</span>
                )}
                <span className="tw-linkish">查看报告 →</span>
              </div>
            </button>
          ))}
        </div>
      )}
      {demo && <p className="tw-footnote">模拟模式 · 学生姓名与统计均为虚构示例。</p>}
    </div>
  )
}
