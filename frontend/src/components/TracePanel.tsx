type Row = Record<string, unknown>

function fmt(value: unknown): string {
  return value === undefined || value === null ? '' : String(value)
}

export default function TracePanel({ trace }: { trace: Row[] }) {
  return (
    <aside className="panel">
      <h2>Trace · what just happened</h2>
      <div className="trace">
        {trace.length === 0 && <div className="note">No trace yet.</div>}
        {trace.map((r, i) => {
          const extra = [
            fmt(r.anchor),
            r.q_id !== undefined ? fmt(r.q_id) : '',
            r.level !== undefined ? `lvl ${fmt(r.level)}` : '',
            r.correct === true ? 'ok' : r.correct === false ? 'x' : '',
          ]
            .filter(Boolean)
            .join(' · ')
          return (
            <div className="row" key={i}>
              <span className="t">{fmt(r.turn)}</span>
              <span>
                <span className="ev">{fmt(r.event)}</span> <span className="k">{extra}</span>
              </span>
            </div>
          )
        })}
      </div>
    </aside>
  )
}
