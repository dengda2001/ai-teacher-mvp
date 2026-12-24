import type { KpProgressView, SummaryPrompt } from '../api/contract'
import { evidenceLabels, kpTitleOf } from '../format'

export function LessonSummary({ prompt, kps }: { prompt: SummaryPrompt; kps: KpProgressView[] }) {
  const { mastered_kp_ids, weak_kp_ids, unverified_kp_ids, chapter_progress: progress } = prompt
  const unavailable = prompt.unavailable_kp_ids ?? []
  const explained = prompt.explained_kp_ids?.filter(id => !unavailable.includes(id)) ?? []
  const evidence = prompt.lesson_evidence
  // Historical summaries may include previous lessons in both coverage and review targets.
  const groups = mastered_kp_ids && unverified_kp_ids ? [
    { label: '已掌握', tone: 'passed', ids: mastered_kp_ids },
    ...(explained.length ? [{ label: evidence ? '教材仅讲解' : '已讲解', tone: 'explained', ids: explained }] : []),
    ...(unavailable.length ? [{ label: '暂无练习', tone: 'unavailable', ids: unavailable }] : []),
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
                  <dd>{ids.length ? ids.map(id => {
                    const kp = kps.find(item => item.id === id)
                    const counts = evidence?.[id]
                    const note = kp && counts && Object.keys(counts).length
                      ? evidenceLabels({ ...kp, correct_by_support: counts }).join('、')
                      : evidence && tone === 'pending' ? '本节无有效作答'
                      : tone === 'unavailable' ? '教材有题，暂不可练'
                      : evidence && tone === 'explained' ? '未验证' : ''
                    return <div key={id}>{kpTitleOf(kps, id)}{note && <div className="bar-caption">{note}</div>}</div>
                  }) : '暂无'}</dd>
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
