import type { KpProgressView, SummaryPrompt } from '../api/contract'
import { kpTitleOf } from '../format'

export function LessonSummary({ prompt, kps }: { prompt: SummaryPrompt; kps: KpProgressView[] }) {
  const { mastered_kp_ids, weak_kp_ids, unverified_kp_ids, chapter_progress: progress } = prompt
  // Historical summaries may include previous lessons in both coverage and review targets.
  const groups = mastered_kp_ids && unverified_kp_ids ? [
    { label: '已掌握', tone: 'passed', ids: mastered_kp_ids },
    ...(prompt.explained_kp_ids?.length ? [{ label: '已讲解', tone: 'explained', ids: prompt.explained_kp_ids }] : []),
    { label: '待巩固', tone: 'weak', ids: weak_kp_ids ?? [] },
    { label: '尚未验证', tone: 'pending', ids: unverified_kp_ids },
  ] : null
  if (!groups && !progress) return null

  return (
    <div className="lesson-summary">
      {groups && (
        <section>
          <strong>本节表现</strong>
          {groups.every(group => !group.ids.length) ? (
            <div>本节暂无知识点记录</div>
          ) : (
            <dl>
              {groups.map(({ label, tone, ids }) => (
                <div key={tone}>
                  <dt className={tone}>{label}</dt>
                  <dd>{ids.length ? ids.map(id => kpTitleOf(kps, id)).join('、') : '暂无'}</dd>
                </div>
              ))}
            </dl>
          )}
        </section>
      )}
      {progress && (
        <section>
          <strong>结课时章节累计{prompt.explained_kp_ids ? ' · 可考核知识点' : ''}</strong>
          <div>已掌握 <b>{progress.mastered} / {progress.total}</b> 个知识点</div>
          {progress.total > 0 && (
            <progress aria-label="结课时章节累计掌握进度" value={progress.mastered} max={progress.total} />
          )}
        </section>
      )}
    </div>
  )
}
