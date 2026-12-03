import Mastery from './components/Mastery'
import Outline from './components/Outline'
import Stage from './components/Stage'
import TracePanel from './components/TracePanel'
import { useSession } from './useSession'

export default function App() {
  const { action, state, trace, error, send, restart, show } = useSession()
  return (
    <>
      <header>
        <div>
          <h1>AI Teacher — Heating Effect of an Electric Current</h1>
          <div className="sub">Vite + React frontend · Python API backend · state in SQLite</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn small ghost" onClick={() => void restart()}>
            Restart
          </button>
        </div>
      </header>

      {error && <div className="errbar">⚠ {error}</div>}

      <div className="layout">
        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Outline state={state} />
          <Mastery state={state} />
        </aside>

        <main className="panel stage">
          <Stage action={action} send={send} restart={restart} show={show} />
        </main>

        <TracePanel trace={trace} />
      </div>
    </>
  )
}
