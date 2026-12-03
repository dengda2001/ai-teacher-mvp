import type { AppState } from '../types'

export default function Mastery({ state }: { state: AppState | null }) {
  const lv = typeof state?.level === 'number' ? state.level : 0
  const th = typeof state?.threshold === 'number' ? state.threshold : 0
  return (
    <section className="panel">
      <h2>Mastery</h2>
      <div className="mastery">
        <div>
          <span className="big">{lv.toFixed(2)}</span>
          <span className="unit">/ 1.0</span>
        </div>
        <div className="gauge">
          <i style={{ width: `${Math.round(lv * 100)}%` }} />
          {th > 0 && <span className="thr" style={{ left: `${Math.round(th * 100)}%` }} />}
        </div>
        <div className="gauge-legend">
          <span>level <b>{lv.toFixed(2)}</b></span>
          <span>threshold <b>{th ? th.toFixed(2) : '–'}</b></span>
        </div>
        <div className="note" style={{ marginTop: 8 }}>
          Mastery = correct practice questions / attempts.
        </div>
      </div>
    </section>
  )
}
