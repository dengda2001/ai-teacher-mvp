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

  const mastery = cur ? Number(cur.mastery) || 0 : 0
  const threshold = cur && cur.threshold > 0 ? cur.threshold : 0.75
  const barWidth = Math.max(2, Math.min(100, (mastery / threshold) * 100))
  const marker = Math.min(96, (threshold / Math.max(threshold * 1.25, 1)) * 100)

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
                  ? '已通过'
                  : kp.status === 'abandoned'
                    ? '已放弃'
                    : ''}
            </span>
          </li>
        ))}
      </ul>
      <hr className="rail-rule" />
      <h2 className="rail-label">当前知识点掌握度</h2>
      {cur ? (
        <>
          <div className="mastery-head">
            <span className="kp">{cur.title}</span>
            <span className="val">
              {mastery.toFixed(2)} / {threshold.toFixed(2)}
            </span>
          </div>
          <div
            className="bar"
            role="progressbar"
            aria-label="当前知识点掌握度"
            aria-valuemin={0}
            aria-valuemax={1}
            aria-valuenow={mastery}
          >
            <i style={{ width: `${barWidth}%` }} />
            <em style={{ left: `calc(${marker}% - 1px)` }} />
          </div>
          <div className="bar-caption">
            {cur.evidence_n > 0
              ? `已计入 ${cur.evidence_n} 次首次作答 · 竖线为通过阈值`
              : '尚未有作答证据 · 竖线为通过阈值'}
          </div>
        </>
      ) : (
        <div className="bar-caption">尚未有作答证据</div>
      )}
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
