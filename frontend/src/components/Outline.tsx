import type { AppState } from '../types'

export default function Outline({ state }: { state: AppState | null }) {
  const nodes = state?.outline ?? []
  return (
    <section className="panel">
      <h2>Outline · {nodes.length} topics</h2>
      <div className="outline">
        {nodes.length === 0 && <div className="note">No outline.</div>}
        {nodes.map((n) => {
          const cls = n.status === 'current' ? 'current' : n.status === 'done' ? 'done' : ''
          const pct = Math.max(0, Math.min(100, (n.level || 0) * 100))
          const thr = Math.max(0, Math.min(100, (n.threshold || 0) * 100))
          return (
            <div key={n.seq} className={`node ${cls}`}>
              <span className="seq">{n.seq}</span>
              <span className="meta">
                <span className="title" title={n.title}>{n.title}</span>
                <span className="bar">
                  <i style={{ width: `${pct}%` }} />
                  <span className="thr-mark" style={{ left: `${thr}%` }} />
                </span>
              </span>
            </div>
          )
        })}
      </div>
    </section>
  )
}
