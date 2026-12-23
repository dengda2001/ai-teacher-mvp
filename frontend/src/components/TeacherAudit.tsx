import { useCallback, useEffect, useState } from 'react'
import type { TeacherAuditQueue, TeacherItemDetail, TeacherReviewResponse } from '../api/contract'
import { TeacherApiError, type TeacherApi } from '../api/teacherApi'
import { TeacherItemPanel } from './TeacherItemPanel'
import { ruleLabel } from '../teacherLabels'

interface Props {
  api: TeacherApi
  demo: boolean
  onPendingCount: (count: number) => void
  onAuthError: () => void
}

export function TeacherAudit({ api, demo, onPendingCount, onAuthError }: Props) {
  const [queue, setQueue] = useState<TeacherAuditQueue | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [chapterFilter, setChapterFilter] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<TeacherItemDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [flash, setFlash] = useState('')

  const applyQueue = useCallback((data: TeacherAuditQueue, preferredId?: string | null) => {
    setQueue(data)
    onPendingCount(data.counts.pending_review)
    setLoadError('')
    setSelectedId(prev => {
      if (preferredId !== undefined) {
        return preferredId && data.items.some(item => item.id === preferredId)
          ? preferredId : (data.items[0]?.id ?? null)
      }
      return prev && data.items.some(item => item.id === prev) ? prev : (data.items[0]?.id ?? null)
    })
  }, [onPendingCount])

  const fetchQueue = useCallback(async (signal?: AbortSignal, preferredId?: string | null) => {
    try {
      const data = await api.getAuditQueue(chapterFilter || null, signal)
      if (signal?.aborted) return
      applyQueue(data, preferredId)
    } catch (err) {
      if (signal?.aborted) return
      if (err instanceof TeacherApiError && (err.status === 401 || err.status === 403)) {
        onAuthError()
        return
      }
      if (err instanceof DOMException && err.name === 'AbortError') return
      setLoadError(err instanceof Error ? err.message : '读取例外队列失败。')
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [api, chapterFilter, applyQueue, onAuthError])

  useEffect(() => {
    const abort = new AbortController()
    void fetchQueue(abort.signal)
    return () => abort.abort()
  }, [fetchQueue])

  useEffect(() => {
    if (!selectedId) return
    const abort = new AbortController()
    setDetailLoading(true)
    setDetailError('')
    setDetail(current => (current && current.id === selectedId ? current : null))
    api.getItem(selectedId, abort.signal).then(data => {
      if (abort.signal.aborted) return
      setDetail(data)
      setDetailLoading(false)
    }).catch(err => {
      if (abort.signal.aborted) return
      setDetailLoading(false)
      if (err instanceof TeacherApiError && (err.status === 401 || err.status === 403)) {
        onAuthError()
        return
      }
      if (err instanceof DOMException && err.name === 'AbortError') return
      setDetailError(err instanceof Error ? err.message : '读取题目详情失败。')
    })
    return () => abort.abort()
  }, [api, selectedId, reloadKey, onAuthError])

  function handleUpdated(result: TeacherReviewResponse) {
    setDetail(result.item)
    const leftQueue = result.item.status !== 3
    setFlash(leftQueue
      ? `${result.item.label} 已「${result.item.review_status_label}」并移出例外队列。`
      : `${result.item.label} 状态已更新为「${result.item.review_status_label}」。`)
    if (leftQueue) setDetail(null)
    let preferred: string | null
    if (leftQueue) {
      const oldItems = queue?.items ?? []
      const index = oldItems.findIndex(item => item.id === result.item.id)
      const remaining = oldItems.filter(item => item.id !== result.item.id)
      preferred = remaining.length
        ? (oldItems.slice(index + 1).find(item => item.id !== result.item.id)?.id ?? remaining[0].id)
        : null
    } else {
      preferred = result.item.id
    }
    void fetchQueue(undefined, preferred)
  }

  function handleConflict() {
    setFlash('状态已变化，已刷新队列与题目详情，请确认后重试。')
    setReloadKey(value => value + 1)
    void fetchQueue(undefined, selectedId)
  }

  const items = queue?.items ?? []
  return (
    <div className="tw-page">
      <div className="tw-page-head">
        <div>
          <div className="tw-eyebrow">题目审核</div>
          <h1>例外队列</h1>
          <p className="tw-muted">只显示自动规则标出的待审例外；自动通过的题目可在「内容库」中发起复核或改判。</p>
        </div>
        {queue && (
          <div className="tw-metrics-inline">
            <span><strong>{queue.counts.pending_review}</strong> 待审例外</span>
            <span><strong>{queue.counts.auto_approved}</strong> 自动通过</span>
            <span><strong>{queue.counts.teacher_approved}</strong> 教师通过</span>
            <span><strong>{queue.counts.retired}</strong> 已退役</span>
            <span><strong>{queue.counts.total}</strong> 总版本</span>
          </div>
        )}
      </div>

      {loading && !queue && <p role="status" className="tw-status-line">正在读取例外队列…</p>}
      {loadError && (
        <div className="tw-error-box" role="alert">
          <p>{loadError}</p>
          <button type="button" className="btn secondary" onClick={() => { setLoading(true); void fetchQueue() }}>重试</button>
        </div>
      )}
      {flash && <p className="tw-flash" role="status">{flash}</p>}

      {queue && (
        <div className="tw-audit-grid">
          <div className="tw-pane-list">
            <div className="tw-list-toolbar">
              <span className="tw-muted">共 {items.length} 道例外</span>
              {queue.chapters.length > 1 && (
                <label className="tw-inline-field">
                  章节
                  <select
                    value={chapterFilter}
                    onChange={event => {
                      setLoading(true)
                      setSelectedId(null)
                      setDetail(null)
                      setDetailLoading(false)
                      setDetailError('')
                      setChapterFilter(event.target.value)
                    }}
                  >
                    <option value="">全部章节</option>
                    {queue.chapters.map(chapter => (
                      <option key={chapter.id} value={chapter.id}>{chapter.subject} · {chapter.title}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            {items.length === 0 ? (
              <div className="tw-empty">
                <strong>没有待审例外</strong>
                <p>当前已发布章节的题目都已处理。可在「内容库」查看或复核任意题目。</p>
              </div>
            ) : (
              <div className="tw-queue-list">
                {items.map(item => (
                  <button
                    type="button"
                    key={item.id}
                    className={`tw-queue-item${selectedId === item.id ? ' selected' : ''}`}
                    aria-pressed={selectedId === item.id}
                    onClick={() => {
                      if (selectedId === item.id) return
                      setSelectedId(item.id)
                      setDetail(null)
                      setFlash('')
                    }}
                  >
                    <div className="tw-queue-item-head">
                      <strong>{item.label}{item.title ? ` · ${item.title}` : ''}</strong>
                      <span className="tw-status" data-review-status={item.review_status}>
                        {item.review_status_label}
                      </span>
                    </div>
                    <p className="tw-muted">
                      {item.knowledge_point?.title ?? '—'} · {item.answer_type_name}
                      {item.retired ? ' · 已退役' : ''}
                    </p>
                    {item.exceptions.length > 0 && (
                      <div className="tw-tag-row">
                        {item.exceptions.map((finding, index) => (
                          <span className="tw-tag" key={`${finding.rule}-${index}`}>{ruleLabel(finding.rule)}</span>
                        ))}
                      </div>
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="tw-pane-detail">
            {detailLoading && !detail && <p role="status" className="tw-status-line">正在读取题目详情…</p>}
            {detailError && (
              <div className="tw-error-box" role="alert">
                <p>{detailError}</p>
                <button type="button" className="btn secondary" onClick={() => setReloadKey(value => value + 1)}>重试</button>
              </div>
            )}
            {!selectedId && items.length === 0 && !detailLoading && (
              <div className="tw-empty tw-empty-row">
                <strong>例外已清空</strong>
                <p>处理结果已写入主库并追加审核历史。</p>
              </div>
            )}
            {detail && (
              <TeacherItemPanel
                key={detail.id}
                api={api}
                item={detail}
                onUpdated={handleUpdated}
                onConflict={handleConflict}
                onAuthError={onAuthError}
              />
            )}
          </div>
        </div>
      )}
      {demo && <p className="tw-footnote">模拟模式 · 审核写回只保存在当前页面内存中，刷新后恢复示例数据。</p>}
    </div>
  )
}
