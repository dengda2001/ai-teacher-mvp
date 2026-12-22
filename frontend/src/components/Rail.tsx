import type { Prompt, Snapshot } from '../api/contract'
import { currentKpIdFor } from '../format'

interface RailProps {
  snapshot: Snapshot
  prompt: Prompt | null
  onCloseRail: () => void
  onLogout: () => void
}

export function Rail({ snapshot, prompt, onCloseRail, onLogout }: RailProps) {
  const kps = snapshot.progress.kps
  const targetId = currentKpIdFor(snapshot, prompt)
  const cur =
    kps.find((k) => k.id === targetId) ??
    kps.find((k) => k.status === 'current') ??
    kps[0] ??
    null

  return (
    <>
      <button
        type="button"
        className="btn ghost rail-close"
        onClick={onCloseRail}
        aria-label="关闭进度面板"
      >
        关闭进度
      </button>
      <h2 className="rail-label">本章进度 · {kps.length} 个教学知识点</h2>
      <ul className="kp-list">
        {kps.map((kp) => (
          <li
            key={kp.id}
            className={`kp-item ${kp.status === 'current' ? 'current' : ''} ${
              kp.status === 'passed' ? 'done' : ''
            }`}
            aria-current={kp.status === 'current' ? 'step' : undefined}
          >
            <span className="num">{String(kp.ordinal).padStart(2, '0')}</span>
            <span className="name">{kp.title}</span>
            <span className="state">
              {kp.status === 'current'
                ? '学习中'
                : kp.status === 'passed'
                  ? kp.assessment_mode === 'explanation_only'
                    ? '已讲解'
                    : kp.correct_by_support?.independent
                      ? '已通过'
                      : '已练习'
                  : kp.status === 'abandoned'
                    ? '已放弃'
                    : ''}
            </span>
          </li>
        ))}
      </ul>
      <hr className="rail-rule" />
      <h2 className="rail-label">当前学习情况</h2>
      {cur?.assessment_mode === 'explanation_only' ? (
        <div className="bar-caption">{cur.status === 'passed' ? '已讲解' : '本段为讲解内容'} · 暂无独立练习</div>
      ) : cur ? (
        <>
          <div className="mastery-head"><span className="kp">{cur.title}</span></div>
          <div className="bar-caption">
            {cur.correct_by_support && Object.keys(cur.correct_by_support).length
              ? [
                  ['独立答对', cur.correct_by_support.independent],
                  ['提示后答对', cur.correct_by_support.hint],
                  ['提问后答对', cur.correct_by_support.question],
                  ['重做答对', cur.correct_by_support.repeat],
                  ['帮助情况未知', cur.correct_by_support.unknown],
                ].filter(([, count]) => count).map(([label, count]) => label + ' ' + count + ' 次').join(' · ')
              : cur.evidence_n ? '已有作答，继续练习' : '还没有作答记录'}
          </div>
        </>
      ) : null}
      <div className="formula-card">
        <h2 className="rail-label">本节公式卡</h2>
        <div className="formula">
          P = VI = I²R = V²/R
          <br />
          W = Pt <span>t 用秒 (s)</span>
          <br />
          E = mcΔT <span>水的比热容 c = 4180</span>
        </div>
      </div>
      <button type="button" className="btn ghost rail-logout" onClick={onLogout}>
        退出登录
      </button>
    </>
  )
}
