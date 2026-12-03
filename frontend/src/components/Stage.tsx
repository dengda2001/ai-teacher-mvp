import { Fragment, useEffect, useState } from 'react'
import type { Action, Block, StepEvent, Visual } from '../types'

const SHOW_ANIMATION = false

interface StageProps {
  action: Action | null
  send: (e: StepEvent) => Promise<Action | null>
  restart: () => void
  show: (a: Action) => void
}

export default function Stage({ action, send, restart, show }: StageProps) {
  const [answer, setAnswer] = useState('')
  useEffect(() => {
    setAnswer('')
  }, [action])

  if (!action) {
    return (
      <div className="intro">
        <h3>Learn one chapter, topic by topic.</h3>
        <p>
          The agent walks you through the outline, shows worked examples, then tests you with
          practice questions.
        </p>
        <button className="btn primary" onClick={() => void send({ type: 'start' })}>
          Start learning
        </button>
      </div>
    )
  }

  const a = action
  switch (a.type) {
    case 'node_enter':
      return (
        <>
          <span className="chip">New topic · #{a.seq}</span>
          <h3>{a.title}</h3>
          <p className="note">
            Threshold {a.threshold} ·{' '}
            {a.has_questions
              ? 'graded practice questions'
              : 'no questions — explain-only, passes automatically'}
          </p>
          <div className="actions">
            <button className="btn primary" onClick={() => void send({ type: 'start' })}>
              Start learning
            </button>
          </div>
        </>
      )

    case 'explain':
      return (
        <>
          {a.blocks && a.blocks.length > 0 ? (
            <Lesson blocks={a.blocks} />
          ) : (
            <>
              <span className="chip">Explanation</span>
              <h3>{a.title || a.kp}</h3>
              <div className="prose">
                {toParagraphs(a.text ?? '').map((p, i) => (
                  <p key={i}>{p}</p>
                ))}
              </div>
            </>
          )}
          <Visuals visuals={a.visuals ?? []} />
          <div className="actions">
            <button className="btn primary" onClick={() => void send({ type: 'start' })}>
              Start practice
            </button>
          </div>
        </>
      )

    case 'ask_example':
      return (
        <>
          <span className="chip example">
            Worked example {(a.index ?? 0) + 1}/{a.total ?? 1}
          </span>
          <div className="qtext">{a.question}</div>
          <textarea
            placeholder="Think it through, then submit. The solution stays hidden until you submit."
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
          />
          <div className="actions">
            <button className="btn primary" onClick={() => void send({ type: 'submit', answer })}>
              Submit
            </button>
            <button className="btn ghost" onClick={() => void send({ type: 'skip_example' })}>
              Show solution
            </button>
          </div>
          <p className="note">Examples don't count toward mastery — they're for learning.</p>
        </>
      )

    case 'solution':
      return (
        <>
          <span className="chip">Solution{a.skipped ? ' (revealed)' : ''}</span>
          <div className="result" style={{ background: '#f8fafc' }}>
            <div className="head">Answer</div>
            {a.solution}
          </div>
          {a.steps && (
            <>
              <div className="head" style={{ fontWeight: 700, marginBottom: 6 }}>
                Steps
              </div>
              <pre className="solution">{a.steps}</pre>
            </>
          )}
          <div className="actions">
            <button className="btn primary" onClick={() => void send({ type: 'start' })}>
              {a.has_more ? 'Next example' : 'Continue to practice'}
            </button>
          </div>
        </>
      )

    case 'ask_question':
      return (
        <>
          <span className="chip">
            Practice question {(a.index ?? 0) + 1}/{a.total ?? 1}
          </span>
          <div className="qtext">{a.question}</div>
          <textarea
            placeholder="Your answer"
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
          />
          <div className="actions">
            <button className="btn primary" onClick={() => void send({ type: 'submit', answer })}>
              Submit answer
            </button>
          </div>
        </>
      )

    case 'feedback':
      return <Feedback a={a} send={send} show={show} />

    case 'needs_judge':
      return <NeedsJudge a={a} send={send} show={show} />

    case 'node_passed':
      return (
        <>
          <div className="result ok">
            <div className="head">Topic passed ✓</div>
            {a.reason}
          </div>
          <div className="actions">
            <NextButton a={a} send={send} show={show} />
          </div>
        </>
      )

    case 'done':
      return <Done a={a} restart={restart} />

    case 'error':
      return (
        <>
          <div className="result bad">
            <div className="head">Something went wrong</div>
            {a.message}
          </div>
          <div className="actions">
            <button className="btn primary" onClick={restart}>
              Restart
            </button>
          </div>
        </>
      )

    default:
      // 兜底：把未知 action 当讲解正文展示，避免白屏
      return (
        <div className="prose">
          <h3>{a.title || a.kp || a.type}</h3>
          {a.text || a.message || ''}
        </div>
      )
  }
}

function toParagraphs(text: string): string[] {
  return text
    .replace(/\s+/g, ' ')
    .split(/(?<=[.!?])(?=[A-Z])/)
    .map((s) => s.trim())
    .filter(Boolean)
}

function Lesson({ blocks }: { blocks: Block[] }) {
  return (
    <div className="lesson">
      {blocks.map((b, i) => {
        switch (b.type) {
          case 'eyebrow':
            return (
              <div key={i} className="eyebrow">
                {b.text}
              </div>
            )
          case 'heading':
            return <h3 key={i}>{b.text}</h3>
          case 'p':
            return <p key={i}>{b.text}</p>
          case 'note':
            return (
              <p key={i} className="lesson-note">
                {b.text}
              </p>
            )
          case 'list':
            return b.ordered ? (
              <ol key={i} className="lesson-list">
                {b.items.map((it, j) => (
                  <li key={j}>{it}</li>
                ))}
              </ol>
            ) : (
              <ul key={i} className="key-points">
                {b.items.map((it, j) => (
                  <li key={j}>{it}</li>
                ))}
              </ul>
            )
          case 'equation':
            return (
              <div key={i} className="formula-box">
                {b.items.map((it, j) => (
                  <div key={j} className="formula-line">
                    {it}
                  </div>
                ))}
              </div>
            )
          case 'table':
            return (
              <div key={i} className="lesson-table">
                {b.caption && <div className="lesson-table-cap">{b.caption}</div>}
                <table>
                  {b.headers.length > 0 && (
                    <thead>
                      <tr>
                        {b.headers.map((h, j) => (
                          <th key={j}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                  )}
                  <tbody>
                    {b.rows.map((row, ri) => (
                      <tr key={ri}>
                        {row.map((cell, ci) => (
                          <td key={ci}>{cell}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          default:
            return null
        }
      })}
    </div>
  )
}

function Visuals({ visuals }: { visuals: Visual[] }) {
  if (visuals.length === 0) return null
  return (
    <div className="visuals">
      {visuals.map((v) =>
        v.kind === 'html' ? (
          <figure key={v.id}>
            {SHOW_ANIMATION ? (
              <iframe src={v.url} sandbox="" style={{ width: 320, height: 220, border: 0 }} />
            ) : (
              <a className="btn small ghost" href={v.url} target="_blank" rel="noopener noreferrer">
                ▶ Open animation
              </a>
            )}
            <figcaption>{v.desc}</figcaption>
          </figure>
        ) : (
          <figure key={v.id}>
            <img src={v.url} alt={v.desc} />
            <figcaption>{v.desc}</figcaption>
          </figure>
        ),
      )}
    </div>
  )
}

function Feedback({ a, send, show }: { a: Action; send: StageProps['send']; show: StageProps['show'] }) {
  const ok = !!a.correct
  const next = a.next
  let label = 'Next topic →'
  let onClick: () => void = () => {
    void send({ type: 'start' })
  }
  if (a.outcome === 'replan') {
    label = 'Re-explain this topic'
    onClick = () => {
      void send({ type: 'start' })
    }
  } else if (next?.type === 'ask_question') {
    label = 'Next question →'
    onClick = () => {
      show(next)
    }
  } else if (next?.type === 'done') {
    label = 'See results'
    onClick = () => {
      show(next)
    }
  } else if (next) {
    label = 'Next topic →'
    onClick = () => {
      show(next)
    }
  }
  return (
    <>
      <div className={`result ${ok ? 'ok' : 'bad'}`}>
        <div className="head">{ok ? '✓ Correct' : '✗ Not quite'}</div>
        {a.detail && <div className="note">{a.detail}</div>}
        {a.feedback && <div style={{ marginTop: 6 }}>{a.feedback}</div>}
        <div className="note" style={{ marginTop: 8 }}>
          Topic mastery <b>{(a.level ?? 0).toFixed(2)}</b> / threshold{' '}
          {(a.threshold ?? 0).toFixed(2)}
          {a.outcome ? ` · ${a.outcome}` : ''}
        </div>
      </div>
      <div className="actions">
        <button className="btn primary" onClick={onClick}>
          {label}
        </button>
      </div>
    </>
  )
}

function NeedsJudge({ a, send, show }: { a: Action; send: StageProps['send']; show: StageProps['show'] }) {
  const next = a.next
  const label = next?.type === 'ask_question' || next?.type === 'done' ? 'Continue →' : 'Continue'
  const onClick: () => void =
    next?.type === 'ask_question' || next?.type === 'done'
      ? () => {
          show(next)
        }
      : () => {
          void send({ type: 'start' })
        }
  return (
    <>
      <div className="result warn">
        <div className="head">Needs manual grading</div>
        <div className="note">
          {a.note || "This question can't be graded mechanically and is skipped (not counted)."}
        </div>
        <div className="qtext" style={{ marginTop: 8 }}>
          {a.question}
        </div>
      </div>
      <div className="actions">
        <button className="btn primary" onClick={onClick}>
          {label}
        </button>
      </div>
    </>
  )
}

function NextButton({ a, send, show }: { a: Action; send: StageProps['send']; show: StageProps['show'] }) {
  const next = a.next
  if (next?.type === 'done') {
    return (
      <button className="btn primary" onClick={() => show(next)}>
        See results
      </button>
    )
  }
  if (next) {
    return (
      <button className="btn primary" onClick={() => show(next)}>
        Continue
      </button>
    )
  }
  return (
    <button className="btn primary" onClick={() => void send({ type: 'start' })}>
      Continue
    </button>
  )
}

function Done({ a, restart }: { a: Action; restart: () => void }) {
  const s = a.summary ?? {}
  const nodeRows = s.nodes ? Object.entries(s.nodes) : []
  return (
    <>
      <span className="chip">Chapter complete</span>
      <h3>Done!</h3>
      <div className="summary">
        <dl>
          {nodeRows.map(([k, v]) => (
            <Fragment key={k}>
              <dt>{k} topics</dt>
              <dd>{v}</dd>
            </Fragment>
          ))}
          <dt>Mastery avg</dt>
          <dd>{s.mastery_avg ?? '–'}</dd>
          <dt>Practice questions</dt>
          <dd>{s.questions ?? '–'}</dd>
          <dt>Correct</dt>
          <dd>{s.correct ?? '–'}</dd>
        </dl>
      </div>
      <div className="actions">
        <button className="btn primary" onClick={restart}>
          Start over
        </button>
      </div>
    </>
  )
}
