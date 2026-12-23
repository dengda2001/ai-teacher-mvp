import { useState } from 'react'
import type { TeacherItemDetail, TeacherReviewAction, TeacherReviewRequest, TeacherReviewResponse } from '../api/contract'
import { Markdown } from '../markdown'
import { TeacherApiError, makeRequestId, type TeacherApi } from '../api/teacherApi'
import { SciText } from './TeacherText'
import { formatTime, ruleLabel } from '../teacherLabels'
import { TeacherVisualGallery } from './TeacherVisuals'

const ACTION_LABELS: Record<TeacherReviewAction, string> = {
  approve: '通过',
  changes_requested: '需修改',
  pending_review: '转待审',
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : String(Number(value.toFixed(6)))
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

function rows(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return []
  return value.filter((entry): entry is Record<string, unknown> => typeof entry === 'object' && entry !== null)
}

function SpecView({ spec }: { spec: Record<string, unknown> }) {
  const type = typeof spec.type === 'string' ? spec.type : ''
  const fields = rows(spec.fields)
  const written = rows(spec.written)
  const parts = rows(spec.parts)
  if (type === 'multi_part' || parts.length) {
    if (!parts.length) return <p className="tw-muted">未提供多小问规格。</p>
    return (
      <div className="tw-spec-list">
        {parts.map((part, index) => {
          const input = typeof part.input === 'object' && part.input !== null
            ? part.input as Record<string, unknown> : {}
          return (
            <div className="tw-spec-card" key={String(part.id ?? index)}>
              <div className="tw-spec-head">
                <strong>{String(part.label ?? part.id ?? `小问 ${index + 1}`)}</strong>
                <span className="tw-chip">{String(part.marks ?? '?')} 分</span>
                <span className="tw-chip">{String(input.kind ?? 'unknown')}</span>
              </div>
              {input.kind === 'numeric' && (
                <ul className="tw-tight-list">
                  {rows(input.fields).map((field, i) => (
                    <li key={i}>
                      {String(field.label ?? field.key)}（{String(field.key)}）＝
                      <strong>{displayValue(field.value)} {String(field.unit ?? '')}</strong>
                      {field.tolerance !== undefined && <span className="tw-muted"> · 容差 ±{displayValue(field.tolerance)}</span>}
                    </li>
                  ))}
                </ul>
              )}
              {input.kind === 'choice' && (
                <ul className="tw-tight-list">
                  {rows(input.options).map((option, i) => (
                    <li key={i}>
                      {String(option.id)}：{String(option.label ?? '')}
                      {Array.isArray(input.correct) && input.correct.includes(option.id) && <strong> ✓</strong>}
                    </li>
                  ))}
                </ul>
              )}
              {input.kind === 'short_text' && (
                <p><strong>评分点：</strong>{String(input.rubric ?? '未提供 rubric')}</p>
              )}
              {input.distinct_group !== undefined && input.distinct_group !== null && (
                <p className="tw-muted">去重组：{String(input.distinct_group)}</p>
              )}
            </div>
          )
        })}
      </div>
    )
  }
  if (fields.length || written.length) {
    return (
      <div className="tw-spec-list">
        {fields.length > 0 && (
          <div className="tw-table-wrap">
            <table className="tw-table">
              <thead>
                <tr><th>字段</th><th>参考答案</th><th>单位</th><th>容差</th></tr>
              </thead>
              <tbody>
                {fields.map((field, index) => (
                  <tr key={String(field.key ?? index)}>
                    <td>{String(field.label ?? field.key)} <span className="tw-muted">（{String(field.key)}）</span></td>
                    <td><strong>{displayValue(field.value)}</strong></td>
                    <td>{String(field.unit ?? '—')}</td>
                    <td>{field.tolerance === undefined ? '—' : `±${displayValue(field.tolerance)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {written.length > 0 && (
          <div className="tw-written-list">
            {written.map((part, index) => (
              <div className="tw-spec-card" key={String(part.key ?? index)}>
                <div className="tw-spec-head">
                  <strong>{String(part.label ?? part.key)}</strong>
                  <span className="tw-chip">{String(part.key)}</span>
                  {part.distinct_group !== undefined && <span className="tw-chip">去重组 {String(part.distinct_group)}</span>}
                </div>
                <p><strong>评分点：</strong>{String(part.rubric ?? '未提供')}</p>
              </div>
            ))}
          </div>
        )}
      </div>
    )
  }
  if (type === 'short_text') {
    return <p className="tw-muted">短答规格未提供逐问评分点（通用语义判分 + 参考答案）。</p>
  }
  return <pre className="tw-pre">{JSON.stringify(spec, null, 2)}</pre>
}

function InputSpecView({ spec }: { spec: Record<string, unknown> }) {
  const kind = typeof spec.kind === 'string' ? spec.kind : 'unknown'
  const fields = rows(spec.fields)
  const written = rows(spec.written)
  return (
    <div className="tw-input-spec">
      <span className="tw-chip">学生输入：{kind}</span>
      {fields.map((field, i) => (
        <span className="tw-chip" key={`f-${i}`}>
          {String(field.label ?? field.key)}{field.unit ? `（${String(field.unit)}）` : ''}
        </span>
      ))}
      {written.map((field, i) => (
        <span className="tw-chip" key={`w-${i}`}>文字：{String(field.label ?? field.key)}</span>
      ))}
    </div>
  )
}

interface Props {
  api: TeacherApi
  item: TeacherItemDetail
  onUpdated: (result: TeacherReviewResponse) => void
  onConflict?: () => void
  onAuthError?: () => void
  onBack?: () => void
  backLabel?: string
}

export function TeacherItemPanel({ api, item, onUpdated, onConflict, onAuthError, onBack, backLabel }: Props) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState<TeacherReviewAction | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  async function submit(action: TeacherReviewAction) {
    const trimmed = note.trim()
    if (action !== 'approve' && !trimmed) {
      setError('需修改或转待审时必须填写原因。')
      setNotice('')
      return
    }
    setBusy(action)
    setError('')
    setNotice('')
    const body: TeacherReviewRequest = {
      action,
      expected_status: item.status,
      expected_review_id: item.history.at(-1)?.id ?? 0,
      request_id: makeRequestId(),
    }
    if (trimmed) body.note = trimmed
    try {
      const result = await api.reviewItem(item.id, body)
      setNote('')
      setNotice(result.replayed
        ? '重复提交已合并，未重复写入审核历史。'
        : `已记录：${ACTION_LABELS[action]}。`)
      onUpdated(result)
    } catch (err) {
      if (err instanceof TeacherApiError) {
        if (err.status === 401 || err.status === 403) {
          onAuthError?.()
          return
        }
        if (err.status === 409) {
          setError(err.message + ' 已请求刷新最新状态，请确认后重试。')
          onConflict?.()
          return
        }
        setError(err.message)
      } else {
        setError('提交失败，请稍后重试。')
      }
    } finally {
      setBusy(null)
    }
  }

  const review = item.review
  const otherVisuals = item.kp_visuals
  return (
    <div className="tw-item-panel">
      {onBack && (
        <button type="button" className="btn ghost tw-back" onClick={onBack}>
          ← 返回{backLabel ?? ''}
        </button>
      )}
      <div className="tw-item-head">
        <div>
          <div className="tw-eyebrow">{item.kind === 'example' ? '例题' : '练习'} · {item.knowledge_point.anchor}</div>
          <h2>{item.label}{item.title ? ` · ${item.title}` : ''}</h2>
          <p className="tw-muted tw-break">{item.knowledge_point.title} · {item.answer_type_name} · 版本 {item.version}</p>
        </div>
        <div className="tw-badge-row">
          <span className="tw-status" data-review-status={review.review_status}>{review.review_status_label}</span>
          {item.retired && <span className="tw-status" data-review-status="rejected">已退役 · 不进入新题池</span>}
          <span className="tw-chip">{review.decision_label}</span>
        </div>
      </div>

      <section className="tw-section">
        <h3>题干</h3>
        <Markdown text={item.stem} />
        <InputSpecView spec={item.input_spec} />
      </section>

      <section className="tw-section">
        <h3>参考答案与评分点</h3>
        {item.answer ? <Markdown text={item.answer} /> : <p className="tw-muted">没有参考答案。</p>}
        <SpecView spec={item.answer_spec} />
      </section>

      <section className="tw-section">
        <h3>解析步骤</h3>
        {item.solution_steps.length ? (
          <ol className="tw-steps">
            {item.solution_steps.map((step, index) => (
              <li key={index}><SciText text={step} /></li>
            ))}
          </ol>
        ) : <p className="tw-muted">未提供解析步骤。</p>}
      </section>

      <section className="tw-section">
        <h3>来源与图示依赖</h3>
        <p className="tw-break">
          来源：{item.source_locator.source ?? '未记录'} · #{item.source_locator.anchor ?? '—'} · {item.source_locator.kind_label} {item.source_locator.number ?? '—'}
        </p>
        {item.source_note && <p className="tw-muted">来源备注：{item.source_note}</p>}
        {review.advisories.length > 0 && (
          <ul className="tw-finding-list">
            {review.advisories.map((finding, index) => (
              <li className="tw-finding advisory" key={`adv-${index}`}>
                <span className="tw-chip">{ruleLabel(finding.rule)}</span>
                <span>{finding.detail}</span>
              </li>
            ))}
          </ul>
        )}
        {item.media_checks.length > 0 ? (
          <ul className="tw-tight-list">
            {item.media_checks.map((check, index) => (
              <li key={index}>
                {check.path ?? '未绑定路径'} · {check.exists ? (check.renderable ? '可渲染' : '存在但无法解析') : '缺失'}
                {check.error && <span className="tw-danger">（{check.error}）</span>}
              </li>
            ))}
          </ul>
        ) : <p className="tw-muted">题目未绑定 media（{item.media.length} 项）。</p>}
        {otherVisuals.length > 0 && (
          <details className="tw-details">
            <summary>本知识点图示（{otherVisuals.length} 个，未绑定到本题）</summary>
            <TeacherVisualGallery visuals={otherVisuals} />
          </details>
        )}
        {item.source_refs.length > 0 && (
          <details className="tw-details">
            <summary>source_refs JSON</summary>
            <pre className="tw-pre">{JSON.stringify(item.source_refs, null, 2)}</pre>
          </details>
        )}
      </section>

      <section className="tw-section">
        <h3>自动规则检查</h3>
        <p className="tw-muted">
          规则集 {review.rule_set ?? '—'} · 通过 {review.rules_passed.length} 项 · checksum {review.checksum ?? '—'}
        </p>
        {review.exceptions.length > 0 ? (
          <ul className="tw-finding-list">
            {review.exceptions.map((finding, index) => (
              <li className="tw-finding exception" key={`ex-${index}`}>
                <span className="tw-chip">{ruleLabel(finding.rule)}</span>
                <span>{finding.detail}</span>
              </li>
            ))}
          </ul>
        ) : <p className="tw-ok">没有自动规则例外。</p>}
        <details className="tw-details">
          <summary>规则明细与 provenance（审核证据）</summary>
          <div className="tw-table-wrap">
            <table className="tw-table">
              <thead><tr><th>检查项</th><th>结果</th></tr></thead>
              <tbody>
                {Object.entries(review.checks).map(([name, value]) => (
                  <tr key={name}><td>{name}</td><td>{String(value)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="tw-muted tw-break">通过的规则：{review.rules_passed.join(', ') || '—'}</p>
          {review.auto_decision && <p className="tw-muted">原始自动决定：{review.auto_decision}</p>}
          <pre className="tw-pre">{JSON.stringify(item.provenance, null, 2)}</pre>
        </details>
      </section>

      <section className="tw-section">
        <h3>审核历史</h3>
        {item.history.length === 0 ? <p className="tw-muted">暂无教师审核记录。</p> : (
          <ol className="tw-history">
            {item.history.slice().reverse().map(row => (
              <li key={row.id}>
                <div className="tw-history-head">
                  <strong>{row.action_label}</strong>
                  <span>{row.prev_status_label} → {row.new_status_label}</span>
                  <span className="tw-muted">{formatTime(row.created_at)}</span>
                </div>
                <p className="tw-muted">
                  审核人：{row.reviewer_name || `#${row.reviewer_id}`}（{row.reviewer_id}）
                  {row.request_id ? ` · 请求 ${row.request_id}` : ''}
                </p>
                {row.note && <p className="tw-break">备注：{row.note}</p>}
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className="tw-section tw-review-form">
        <h3>教师审核</h3>
        <p className="tw-note">
          通过后题目立即进入新选题；需修改 / 转待审会移出新题池并保留历史作答与旧版本。审核人记为当前教师配置。
        </p>
        <label>
          审核备注（通过时可选；需修改 / 转待审必填）
          <textarea
            rows={3}
            value={note}
            maxLength={2000}
            onChange={event => setNote(event.target.value)}
            placeholder="例如：Q12 需要拆分为逐问 rubric，或确认容差口径……"
            disabled={busy !== null}
          />
        </label>
        <div className="tw-actions">
          <button type="button" className="btn primary" disabled={busy !== null} onClick={() => void submit('approve')}>
            {busy === 'approve' ? '提交中…' : '通过'}
          </button>
          <button type="button" className="btn secondary" disabled={busy !== null} onClick={() => void submit('changes_requested')}>
            {busy === 'changes_requested' ? '提交中…' : '需修改'}
          </button>
          <button type="button" className="btn secondary" disabled={busy !== null} onClick={() => void submit('pending_review')}>
            {busy === 'pending_review' ? '提交中…' : '转待审'}
          </button>
        </div>
        {error && <p className="tw-error" role="alert">{error}</p>}
        {notice && <p className="tw-ok" role="status">{notice}</p>}
      </section>
    </div>
  )
}
