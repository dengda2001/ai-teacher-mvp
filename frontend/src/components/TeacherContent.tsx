import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type {
  TeacherBlock,
  TeacherChapterContent,
  TeacherChapterSource,
  TeacherChapterSummary,
  TeacherItemDetail,
  TeacherItemSummary,
  TeacherKnowledgePointContent,
  TeacherReviewResponse,
} from '../api/contract'
import { TeacherApiError, type TeacherApi } from '../api/teacherApi'
import { TeacherItemPanel } from './TeacherItemPanel'
import { SciText } from './TeacherText'
import { ruleLabel } from '../teacherLabels'
import { TeacherVisualGallery } from './TeacherVisuals'

interface Props {
  api: TeacherApi
  demo: boolean
  onAuthError: () => void
}

function payloadObject(payload: TeacherBlock['payload']): Record<string, unknown> {
  return payload && !Array.isArray(payload) ? payload : {}
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.map(entry => String(entry))
}

function BlockView({ block }: { block: TeacherBlock }) {
  const payload = payloadObject(block.payload)
  switch (block.kind_name) {
    case 'eyebrow':
      return <p className="tw-block-eyebrow"><SciText text={block.text} /></p>
    case 'heading':
      return <h3 className="tw-block-heading"><SciText text={block.text} /></h3>
    case 'note':
      return <div className="tw-block-note"><SciText text={block.text} /></div>
    case 'list_unordered':
    case 'list_ordered': {
      const items = stringList(payload.items)
      const list = items.length ? items : block.text.split('\n').filter(Boolean)
      const Tag = block.kind_name === 'list_ordered' ? 'ol' : 'ul'
      return (
        <Tag className="tw-block-list">
          {list.map((item, index) => <li key={index}><SciText text={item} /></li>)}
        </Tag>
      )
    }
    case 'equation': {
      const title = String(payload.title ?? '')
      const items = stringList(payload.items)
      const lines = items.length ? items : block.text.split('\n').filter(Boolean)
      return (
        <div className="tw-formula-block">
          {title && <div className="tw-formula-title">{title}</div>}
          {lines.map((line, index) => <div className="tw-formula-line" key={index}><SciText text={line} /></div>)}
        </div>
      )
    }
    case 'table': {
      const caption = String(payload.caption ?? '')
      const headers = stringList(payload.headers)
      const bodyRows = Array.isArray(payload.rows)
        ? payload.rows.map(row => (Array.isArray(row) ? row.map(String) : [String(row)]))
        : []
      return (
        <div className="tw-table-wrap tw-block-table">
          <table className="tw-table">
            {caption && <caption>{caption}</caption>}
            {headers.length > 0 && (
              <thead>
                <tr>{headers.map((header, index) => <th key={index}><SciText text={header} /></th>)}</tr>
              </thead>
            )}
            <tbody>
              {bodyRows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => <td key={cellIndex}><SciText text={cell} /></td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
    }
    default:
      return <p className="tw-block-p"><SciText text={block.text} /></p>
  }
}

function ItemCard({ item, onOpen }: { item: TeacherItemSummary; onOpen: () => void }) {
  return (
    <button type="button" className="tw-item-card" onClick={onOpen}>
      <div className="tw-item-card-head">
        <strong>{item.label}{item.title ? ` · ${item.title}` : ''}</strong>
        <span className="tw-status" data-review-status={item.review_status}>{item.review_status_label}</span>
      </div>
      <p className="tw-muted">
        {item.answer_type_name} · {item.decision_label}{item.retired ? ' · 已退役' : ''}
      </p>
      <p className="tw-stem-preview"><SciText text={item.stem} /></p>
      {item.exceptions.length > 0 && (
        <div className="tw-tag-row">
          {item.exceptions.map((finding, index) => (
            <span className="tw-tag" key={`${finding.rule}-${index}`}>{ruleLabel(finding.rule)}</span>
          ))}
        </div>
      )}
      <span className="tw-linkish">查看教师详情与复核 →</span>
    </button>
  )
}

function KpDetail({
  kp, section, setSection, items, query, onOpenItem, onSource,
}: {
  kp: TeacherKnowledgePointContent
  section: 'lesson' | 'examples' | 'practices'
  setSection: (section: 'lesson' | 'examples' | 'practices') => void
  items: (kind: 'examples' | 'practices') => TeacherItemSummary[]
  query: string
  onOpenItem: (id: string) => void
  onSource: () => void
}) {
  const examples = items('examples')
  const practices = items('practices')
  const hasEquationBlock = kp.blocks.some(block => block.kind_name === 'equation')
  return (
    <div className="tw-kp">
      <div className="tw-kp-head">
        <div>
          <div className="tw-eyebrow">知识点 {kp.ordinal} · #{kp.anchor}</div>
          <h2>{kp.title}</h2>
          <p className="tw-muted">
            {kp.mode === 'explanation_only'
              ? '仅讲解（explanation_only）'
              : `证据模式 · 最少 ${kp.min_evidence} 次有效作答 · 阈值 ${kp.threshold.toFixed(2)}`}
            {' · '}例题 {kp.counts.examples} · 练习 {kp.counts.practices}
            {kp.counts.pending > 0 ? ` · 待审 ${kp.counts.pending}` : ''}
          </p>
        </div>
        <button type="button" className="btn secondary" onClick={onSource}>原教材预览</button>
      </div>

      <div className="tw-tabs" role="tablist" aria-label="知识点内容">
        <button type="button" role="tab" aria-selected={section === 'lesson'} className={section === 'lesson' ? 'active' : ''} onClick={() => setSection('lesson')}>
          教材讲义
        </button>
        <button type="button" role="tab" aria-selected={section === 'examples'} className={section === 'examples' ? 'active' : ''} onClick={() => setSection('examples')}>
          例题（{examples.length}）
        </button>
        <button type="button" role="tab" aria-selected={section === 'practices'} className={section === 'practices' ? 'active' : ''} onClick={() => setSection('practices')}>
          练习（{practices.length}）
        </button>
      </div>

      {section === 'lesson' && (
        <div className="tw-lesson-blocks">
          {kp.blocks.length === 0 && <p className="tw-muted">本知识点暂无讲义 blocks。</p>}
          {kp.blocks.map(block => <BlockView key={block.id} block={block} />)}
          {!hasEquationBlock && kp.equations.length > 0 && (
            <section className="tw-section">
              <h3>公式</h3>
              {kp.equations.map(equation => (
                <div className="tw-formula-block" key={equation.id}>
                  {equation.alt_text && <div className="tw-formula-title">{equation.alt_text}</div>}
                  {equation.text.split('\n').filter(Boolean).map((line, index) => (
                    <div className="tw-formula-line" key={index}><SciText text={line} /></div>
                  ))}
                </div>
              ))}
            </section>
          )}
          {kp.visuals.length > 0 && (
            <section className="tw-section">
              <h3>图示</h3>
              <TeacherVisualGallery visuals={kp.visuals} />
            </section>
          )}
        </div>
      )}

      {section === 'examples' && (
        <div className="tw-item-list">
          {examples.length === 0 && <p className="tw-muted">{query ? '没有匹配的例题。' : '本知识点暂无例题。'}</p>}
          {examples.map(item => <ItemCard key={item.id} item={item} onOpen={() => onOpenItem(item.id)} />)}
        </div>
      )}

      {section === 'practices' && (
        <div className="tw-item-list">
          {practices.length === 0 && <p className="tw-muted">{query ? '没有匹配的练习。' : '本知识点暂无练习。'}</p>}
          {practices.map(item => <ItemCard key={item.id} item={item} onOpen={() => onOpenItem(item.id)} />)}
        </div>
      )}
    </div>
  )
}

export function TeacherContent({ api, demo, onAuthError }: Props) {
  const [chapters, setChapters] = useState<TeacherChapterSummary[] | null>(null)
  const [chapterError, setChapterError] = useState('')
  const [chapterCode, setChapterCode] = useState<string | null>(null)
  const [chapter, setChapter] = useState<TeacherChapterContent | null>(null)
  const [contentLoading, setContentLoading] = useState(false)
  const [contentError, setContentError] = useState('')
  const [selectedKpId, setSelectedKpId] = useState<string | null>(null)
  const [section, setSection] = useState<'lesson' | 'examples' | 'practices'>('lesson')
  const [query, setQuery] = useState('')
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null)
  const [itemDetail, setItemDetail] = useState<TeacherItemDetail | null>(null)
  const [itemLoading, setItemLoading] = useState(false)
  const [itemError, setItemError] = useState('')
  const [itemReloadKey, setItemReloadKey] = useState(0)
  const [sourceOpen, setSourceOpen] = useState(false)
  const [sourceLoading, setSourceLoading] = useState(false)
  const [sourceError, setSourceError] = useState('')
  const [source, setSource] = useState<TeacherChapterSource | null>(null)
  const sourceAbort = useRef<AbortController | null>(null)
  const chapterRequest = useRef(0)

  const handleAuthError = useCallback((err: unknown): boolean => {
    if (err instanceof TeacherApiError && (err.status === 401 || err.status === 403)) {
      onAuthError()
      return true
    }
    return false
  }, [onAuthError])

  useEffect(() => {
    const abort = new AbortController()
    api.getContentChapters(abort.signal).then(result => {
      if (abort.signal.aborted) return
      setChapters(result.chapters)
      setChapterCode(prev => prev && result.chapters.some(ch => ch.id === prev)
        ? prev : (result.chapters[0]?.id ?? null))
    }).catch(err => {
      if (abort.signal.aborted) return
      if (handleAuthError(err)) return
      setChapterError(err instanceof Error ? err.message : '读取章节列表失败。')
    })
    return () => abort.abort()
  }, [api, handleAuthError])

  const fetchChapter = useCallback(async (code: string, signal?: AbortSignal, preserve = false) => {
    const requestId = ++chapterRequest.current
    if (!preserve) setContentLoading(true)
    setContentError('')
    try {
      const data = await api.getChapter(code, signal)
      if (signal?.aborted || requestId !== chapterRequest.current) return
      setChapter(data)
      setSelectedKpId(prev => prev && data.knowledge_points.some(kp => kp.id === prev)
        ? prev : (data.knowledge_points[0]?.id ?? null))
      if (!preserve) {
        setSelectedItemId(null)
        setItemDetail(null)
      }
      setContentLoading(false)
    } catch (err) {
      if (signal?.aborted || requestId !== chapterRequest.current) return
      setContentLoading(false)
      if (handleAuthError(err)) return
      setContentError(err instanceof Error ? err.message : '读取章节内容失败。')
    }
  }, [api, handleAuthError])

  useEffect(() => {
    if (!chapterCode) return
    const abort = new AbortController()
    void fetchChapter(chapterCode, abort.signal)
    return () => abort.abort()
  }, [chapterCode, fetchChapter])

  useEffect(() => {
    if (!selectedItemId) return
    const abort = new AbortController()
    setItemLoading(true)
    setItemError('')
    setItemDetail(current => (current && current.id === selectedItemId ? current : null))
    api.getItem(selectedItemId, abort.signal).then(data => {
      if (abort.signal.aborted) return
      setItemDetail(data)
      setItemLoading(false)
    }).catch(err => {
      if (abort.signal.aborted) return
      setItemLoading(false)
      if (handleAuthError(err)) return
      setItemError(err instanceof Error ? err.message : '读取题目详情失败。')
    })
    return () => abort.abort()
  }, [api, selectedItemId, itemReloadKey, handleAuthError])

  useEffect(() => {
    if (!sourceOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSourceOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [sourceOpen])

  useEffect(() => () => sourceAbort.current?.abort(), [])

  const needle = query.trim().toLowerCase()
  const filteredKps = useMemo(() => {
    if (!chapter) return []
    if (!needle) return chapter.knowledge_points
    return chapter.knowledge_points.filter(kp =>
      [kp.title, kp.anchor, kp.code].some(value => value.toLowerCase().includes(needle))
      || kp.blocks.some(block => block.text.toLowerCase().includes(needle))
      || kp.items.some(item =>
        [item.label, item.title, item.stem, item.code].some(value => value.toLowerCase().includes(needle))),
    )
  }, [chapter, needle])
  const selectedKp = filteredKps.find(kp => kp.id === selectedKpId) ?? filteredKps[0] ?? null

  function itemsFor(kp: TeacherKnowledgePointContent, kind: 'examples' | 'practices') {
    const list = kp.items.filter(item => (kind === 'examples' ? item.kind === 'example' : item.kind === 'practice'))
    if (!needle) return list
    return list.filter(item =>
      [item.label, item.title, item.stem, item.code].some(value => value.toLowerCase().includes(needle)))
  }

  function openItem(id: string) {
    setSelectedItemId(id)
    setItemDetail(null)
    setItemError('')
  }

  function handleUpdated(result: TeacherReviewResponse) {
    setItemDetail(result.item)
    if (chapterCode) void fetchChapter(chapterCode, undefined, true)
  }

  function handleConflict() {
    setItemReloadKey(value => value + 1)
    if (chapterCode) void fetchChapter(chapterCode, undefined, true)
  }

  async function openSource() {
    if (!chapterCode) return
    setSourceOpen(true)
    if (source || sourceLoading) return
    sourceAbort.current?.abort()
    const abort = new AbortController()
    sourceAbort.current = abort
    setSourceLoading(true)
    setSourceError('')
    try {
      const data = await api.getChapterSource(chapterCode, abort.signal)
      if (abort.signal.aborted) return
      setSource(data)
    } catch (err) {
      if (abort.signal.aborted) return
      if (handleAuthError(err)) return
      setSourceError(err instanceof Error ? err.message : '读取原教材失败。')
    } finally {
      if (!abort.signal.aborted) setSourceLoading(false)
    }
  }

  const selectedSectionLabel = section === 'examples' ? '例题列表' : '练习列表'

  return (
    <div className="tw-page">
      <div className="tw-page-head">
        <div>
          <div className="tw-eyebrow">内容库</div>
          <h1>知识点、试题与教材</h1>
          <p className="tw-muted">只读主库已发布章节；教师可查看答案、评分点、解析步骤与审核状态，并可对任意题目发起复核。</p>
        </div>
        {chapters && chapters.length > 1 && (
          <label className="tw-inline-field">
            章节
            <select
              value={chapterCode ?? ''}
              onChange={event => {
                chapterRequest.current += 1
                sourceAbort.current?.abort()
                setChapterCode(event.target.value || null)
                setChapter(null)
                setSelectedKpId(null)
                setSelectedItemId(null)
                setItemDetail(null)
                setSource(null)
                setSourceOpen(false)
                setSourceLoading(false)
                setSourceError('')
                setQuery('')
              }}
            >
              {chapters.map(chapterItem => (
                <option key={chapterItem.id} value={chapterItem.id}>
                  {chapterItem.subject} · {chapterItem.title}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {chapterError && (
        <div className="tw-error-box" role="alert"><p>{chapterError}</p></div>
      )}
      {!chapters && !chapterError && <p role="status" className="tw-status-line">正在读取章节列表…</p>}
      {chapters && chapters.length === 0 && (
        <div className="tw-empty">
          <strong>暂无已发布章节</strong>
          <p>主库发布章节后会自动出现在内容库。</p>
        </div>
      )}

      {chapters && chapters.length > 0 && (
        <div className="tw-content-grid">
          <aside className="tw-tree" aria-label="章节与知识点">
            <div className="tw-tree-title">
              <strong>{chapter?.title ?? chapters.find(ch => ch.id === chapterCode)?.title ?? '章节'}</strong>
              <span className="tw-muted">{chapter?.subject ?? chapters.find(ch => ch.id === chapterCode)?.subject}</span>
            </div>
            <label className="tw-search">
              搜索
              <input
                type="search"
                value={query}
                onChange={event => setQuery(event.target.value)}
                placeholder="知识点、题干、Q12…"
              />
            </label>
            <div className="tw-tree-kps">
              {contentLoading && !chapter && <p className="tw-muted">正在读取章节内容…</p>}
              {contentError && !chapter && (
                <div className="tw-error-box" role="alert">
                  <p>{contentError}</p>
                  {chapterCode && <button type="button" className="btn secondary" onClick={() => void fetchChapter(chapterCode)}>重试</button>}
                </div>
              )}
              {chapter && filteredKps.length === 0 && (
                <p className="tw-muted">没有匹配「{query.trim()}」的知识点或题目。</p>
              )}
              {filteredKps.map(kp => (
                <button
                  type="button"
                  key={kp.id}
                  className={`tw-kp-button${selectedKp?.id === kp.id ? ' selected' : ''}`}
                  onClick={() => {
                    setSelectedKpId(kp.id)
                    setSelectedItemId(null)
                    setItemDetail(null)
                    setSection('lesson')
                  }}
                >
                  <span className="tw-kp-button-title">{kp.ordinal}. {kp.title}</span>
                  <span className="tw-kp-button-meta">
                    例 {kp.counts.examples} · 练 {kp.counts.practices}
                    {!kp.is_teachable ? ' · 工具节' : ''}
                  </span>
                  {kp.counts.pending > 0 && (
                    <span className="tw-status" data-review-status="pending_review">待审 {kp.counts.pending}</span>
                  )}
                </button>
              ))}
            </div>
          </aside>

          <section className="tw-main-pane">
            {contentError && chapter && (
              <div className="tw-error-box" role="alert"><p>{contentError}</p></div>
            )}
            {selectedItemId ? (
              <>
                {itemLoading && !itemDetail && <p role="status" className="tw-status-line">正在读取题目详情…</p>}
                {itemError && (
                  <div className="tw-error-box" role="alert">
                    <p>{itemError}</p>
                    <button type="button" className="btn secondary" onClick={() => setItemReloadKey(value => value + 1)}>重试</button>
                  </div>
                )}
                {itemDetail && (
                  <TeacherItemPanel
                    key={itemDetail.id}
                    api={api}
                    item={itemDetail}
                    onUpdated={handleUpdated}
                    onConflict={handleConflict}
                    onAuthError={onAuthError}
                    onBack={() => { setSelectedItemId(null); setItemDetail(null) }}
                    backLabel={selectedSectionLabel}
                  />
                )}
              </>
            ) : (
              <>
                {!chapter && !contentLoading && !contentError && (
                  <p className="tw-muted">请选择左侧知识点。</p>
                )}
                {chapter && !selectedKp && filteredKps.length === 0 && (
                  <div className="tw-empty"><strong>没有匹配内容</strong><p>清空搜索或换一个关键词。</p></div>
                )}
                {selectedKp && (
                  <KpDetail
                    kp={selectedKp}
                    section={section}
                    setSection={setSection}
                    items={kind => itemsFor(selectedKp, kind)}
                    query={needle}
                    onOpenItem={openItem}
                    onSource={() => void openSource()}
                  />
                )}
              </>
            )}
          </section>
        </div>
      )}

      {sourceOpen && (
        <div className="tw-modal" role="dialog" aria-modal="true" aria-label="原教材预览">
          <div className="tw-modal-card">
            <div className="tw-modal-head">
              <div>
                <strong>原教材预览</strong>
                {source && <span className="tw-muted"> · {source.path} · SHA-256 {source.sha256.slice(0, 16)}…</span>}
              </div>
              <button type="button" className="btn secondary" onClick={() => setSourceOpen(false)}>关闭</button>
            </div>
            {sourceLoading && <p role="status" className="tw-status-line">正在读取原教材…</p>}
            {sourceError && <p className="tw-error" role="alert">{sourceError}</p>}
            {source && (
              <iframe
                className="tw-source-frame"
                title="原教材预览（沙箱）"
                sandbox=""
                srcDoc={source.html}
                referrerPolicy="no-referrer"
              />
            )}
            <p className="tw-footnote">原教材在沙箱 iframe 中渲染（sandbox 不含 allow-scripts），不会把原文脚本注入工作台。</p>
          </div>
        </div>
      )}
      {demo && <p className="tw-footnote">模拟模式 · 内容与答案为虚构示例，审核操作只保存在当前页面内存。</p>}
    </div>
  )
}
