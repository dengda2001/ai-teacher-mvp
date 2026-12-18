import type { ApiError, MeResponse, Snapshot } from '../api/contract'
import { kpTitleOf } from '../format'

interface OpenLessonScreenProps {
  me: MeResponse | null
  busy: boolean
  openError: ApiError | null
  openCompleteSnapshot: Snapshot | null
  onOpen: () => void
  onRetry: () => void
  onLogout: () => void
}

export function OpenLessonScreen({
  me,
  busy,
  openError,
  openCompleteSnapshot,
  onOpen,
  onRetry,
  onLogout,
}: OpenLessonScreenProps) {
  const isComplete = Boolean(
    openCompleteSnapshot || openError?.code === 'chapter_complete',
  )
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
          <div className="eyebrow">Physics · Chapter 23</div>
          <h1 className="screen-title">Heating Effect of an Electric Current</h1>
          <p className="screen-lead">
            40 分钟一对一课堂 · 9 个教学知识点。老师会按知识点讲解、出例题和练习，并根据你的作答给出反馈。
          </p>
          <div className="summary-grid screen-summary-grid">
            <div className="summary-cell">
              <div className="k">本节时长</div>
              <div className="v">40 分钟（使用 1 课时）</div>
            </div>
            <div className="summary-cell">
              <div className="k">学习内容</div>
              <div className="v">电功率、焦耳热、家庭电路与用电安全</div>
            </div>
          </div>
          {openError ? (
            <div className="error-banner" role="alert">
              <div className="error-text">
                <b>
                  {openError.code === 'insufficient_credit'
                    ? '课时余额不足'
                    : openError.code === 'chapter_not_available'
                      ? '当前章节暂不可开课'
                      : '开课失败'}
                </b>
                {openError.message}
              </div>
            </div>
          ) : null}
          <div className="screen-actions">
            <button
              type="button"
              className="btn primary screen-primary"
              onClick={openError ? onRetry : onOpen}
              disabled={busy}
            >
              {busy ? '正在准备课程…' : openError ? '重新检查' : '开始学习'}
            </button>
            {openError ? (
              <button type="button" className="btn ghost" onClick={onLogout}>
                退出登录
              </button>
            ) : null}
          </div>
          <p className="screen-note">
            点击「开始学习」将开始一节 40 分钟课程并扣除 1 课时；若已有进行中的课次会直接续课，不重复扣费。
          </p>
        </div>
      )}
    </div>
  )
}
