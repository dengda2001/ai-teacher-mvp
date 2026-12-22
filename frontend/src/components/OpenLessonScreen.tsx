import { LessonAction } from './LessonAction'
import { useEffect, useState } from 'react'
import type { ApiError, MeResponse, Snapshot, ChaptersResponse, ChapterSummary } from '../api/contract'
import { kpTitleOf } from '../format'

interface OpenLessonScreenProps {
  me: MeResponse | null
  busy: boolean
  openError: ApiError | null
  openCompleteSnapshot: Snapshot | null
  onOpen: (id: string, mode?: 'resume' | 'remedial') => void
  getChapters: () => Promise<ChaptersResponse>
  onLogout: () => void
}

export function OpenLessonScreen({
  me,
  busy,
  openError,
  openCompleteSnapshot,
  onOpen,
  getChapters,
  onLogout,
}: OpenLessonScreenProps) {
  const [chapters, setChapters] = useState<ChapterSummary[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [request, setRequest] = useState(0)
  useEffect(() => {
    let active = true
    getChapters().then(result => {
      if (active) setChapters(result.chapters)
    }).catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [getChapters, request, openError])
  const isComplete = Boolean(chapters?.length === 1 && openCompleteSnapshot)
  const summaryPrompt =
    openCompleteSnapshot?.prompt?.kind === 'summary' ? openCompleteSnapshot.prompt : null
  const completeText = summaryPrompt?.text ?? openError?.message ?? '本章已全部掌握，无需再开新节。'
  const covered = summaryPrompt?.covered_kp_ids ?? []
  const kps = openCompleteSnapshot?.progress.kps ?? []

  return (
    <div className="screen">
      <div className="screen-top">
        <div className="wordmark">
          AI Teacher <small>Leaving Cert</small>
        </div>
        <div className="screen-user">
          {me ? <span>{me.display_name}</span> : null}
          <button type="button" className="btn ghost" onClick={onLogout}>
            退出登录
          </button>
        </div>
      </div>

      {isComplete ? (
        <div className="screen-card">
          <div className="eyebrow">章节完成</div>
          <h1 className="screen-title">本章已完成</h1>
          <p className="screen-lead">{completeText}</p>
          {covered.length > 0 ? (
            <div className="summary-grid screen-summary-grid">
              <div className="summary-cell">
                <div className="k">已完成知识点</div>
                <div className="v">{covered.map((id) => kpTitleOf(kps, id)).join('、')}</div>
              </div>
              <div className="summary-cell">
                <div className="k">下一步</div>
                <div className="v">本章已全部掌握，无需再开新节。</div>
              </div>
            </div>
          ) : null}
          <div className="screen-actions">
            <button type="button" className="btn ghost" onClick={onLogout}>
              退出登录
            </button>
          </div>
        </div>
      ) : (
        <div className="screen-card">
          <div className="eyebrow">Leaving Cert</div>
          <h1 className="screen-title">选择学习章节</h1>
          {failed ? (
            <button className="btn ghost" onClick={() => { setFailed(false); setRequest(request + 1) }}>
              目录加载失败，点击重试
            </button>
          ) : chapters === null ? <p role="status">正在加载课程…</p> :
            chapters.length === 0 ? <p>暂时没有可学习的章节。</p> : null}
          {openError && <p role="alert">{openError.message}</p>}
          {chapters?.map(chapter => (
            <div className="chapter-row" key={chapter.chapter_id}>
              <div>
                <small>{chapter.subject}</small>
                <h2>{chapter.title}</h2>
                {chapter.next?.targets?.length ? <p>需要复习：{chapter.next.targets.join('、')}</p> : null}
              </div>
              {chapter.next ? (
                <LessonAction next={chapter.next} busy={busy} onOpen={mode => onOpen(chapter.chapter_id, mode)} />
              ) : chapter.status === 'completed' || chapter.status === 'review' ? (
                <span>{chapter.status === 'completed' ? '已完成' : '待复习'}</span>
              ) : (
                <button type="button" className="btn primary" disabled={busy}
                  onClick={() => onOpen(chapter.chapter_id, chapter.status === 'active' ? 'resume' : undefined)}>
                  {chapter.status === 'active' ? '继续学习（免费）' : '开始学习'}
                </button>
              )}
            </div>
          ))}
          <p className="screen-note">
            新课 40 分钟，开始时扣除课时。继续已有课堂不重复扣费，切换章节时原课堂继续计时。
          </p>
        </div>
      )}
    </div>
  )
}
