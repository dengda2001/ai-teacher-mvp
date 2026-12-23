import { type RefObject, useEffect, useLayoutEffect, useRef } from 'react'
import type {
  ExampleEntry,
  ExplainEntry,
  FollowupEntry,
  InputSpec,
  PracticeEntry,
  ReviewEntry,
  Snapshot,
  StudentInput,
  SummaryEntry,
  TimelineEntry,
  VisualView,
} from '../api/contract'
import { followupStageLabel, kpTitleOf, supportLabels, verdictMeta } from '../format'
import { Markdown } from '../markdown'
import type { LessonState } from '../state/lessonReducer'

interface TimelineProps {
  scrollRef: RefObject<HTMLElement | null>
  onZoom: (visual: VisualView) => void
  onHistoryChange: (reading: boolean) => void
  snapshot: Snapshot
  state: LessonState
}

function SubmissionView({ input, submitted }: { input: InputSpec | null | undefined; submitted: StudentInput | null }) {
  if (!submitted) return null
  if (submitted.kind === 'multi_part') {
    const parts = input?.kind === 'multi_part' ? input.parts :
      Object.keys(submitted.parts).map(id => ({ id, label: id, input: null }))
    return parts.map(part => (
      <div key={part.id} className="hist-sub">
        <b>{part.label}</b>
        {Object.hasOwn(submitted.parts, part.id)
          ? <SubmissionView input={part.input} submitted={submitted.parts[part.id]} />
          : '（未答）'}
      </div>
    ))
  }
  if (submitted.kind === 'numeric') {
    const fields =
      input && input.kind === 'numeric' && input.fields
        ? input.fields
        : Object.keys(submitted.values ?? {}).map((key) => ({ key, label: key, unit: undefined as string | undefined }))
    const values = submitted.values ?? {}
    return (
      <div className="hist-values">
        {fields.map((f) => {
          const value = values[f.key]
          return (
            <span key={f.key}>
              {f.key} = <b>{value == null || value === '' ? '—' : value} {f.unit ?? ''}</b>
            </span>
          )
        })}
        {input?.kind === 'numeric' && input.written?.map(({ key, label }) => (
          <div className="hist-written" key={key}>
            {label}：{values[key]?.trim() || '未作答'}
          </div>
        ))}
      </div>
    )
  }
  if (submitted.kind === 'short_text') {
    return (
      <div className="hist-sub">
        <b>作答：</b>
        {submitted.text || '（空）'}
      </div>
    )
  }
  if (submitted.kind === 'symbolic') {
    return (
      <div className="hist-sub">
        <b>作答：</b>
        {submitted.expression || ''}
      </div>
    )
  }
  if (submitted.kind === 'choice') {
    return (
      <div className="hist-sub">
        <b>作答：</b>
        {(submitted.selected ?? []).map(id => input?.kind === 'choice'
          ? input.options.find(o => o.id === id)?.label ?? id : id).join('、') || '（空）'}
      </div>
    )
  }
  return <div className="hist-sub">{JSON.stringify(submitted)}</div>
}

function ExplainBlock({ entry, streaming, onZoom }: {
  entry: ExplainEntry
  streaming: boolean
  onZoom: TimelineProps['onZoom']
}) {
  return (
    <article className="entry entry-explain" data-entry={entry.id}>
      <div className="entry-meta">
        <span>讲解</span>
        <span className="sep">·</span>
        <span>
          第 {entry.segment_index}/{entry.segment_total} 段
          {entry.title ? ` · ${entry.title}` : ''}
        </span>
        <span className="sep">·</span>
        <span>{entry.kp_title || entry.kp_id}</span>
      </div>
      <h3 className="entry-title">{entry.title || '讲解'}</h3>
      <Markdown text={entry.text} streaming={streaming} className="prose" />
      {(entry.equations ?? []).map((eq, idx) => (
        <div className="equation-row" key={`${entry.id}-eq-${idx}`}>
          <span className="k">公式</span>
          {eq.text}
        </div>
      ))}
      {(entry.visuals ?? []).map((visual) => {
        if (visual.kind === 'svg') {
          return (
            <figure className="figure" key={visual.id}>
              <button type="button" className="figure-zoom" onClick={() => onZoom(visual)}>
                <img src={visual.url} alt={visual.description || visual.id} loading="lazy" />
                <span>放大查看</span>
              </button>
              <figcaption>
                <b>图示 · {visual.id}</b>
                {visual.description || ''}
              </figcaption>
            </figure>
          )
        }
        if (visual.kind === 'html') {
          return (
            <figure className="figure figure-html" key={visual.id}>
              <iframe
                src={visual.url}
                title={visual.description || visual.id}
                sandbox="allow-scripts"
              />
              <figcaption>
                <b>图示 · {visual.id}</b>
                {visual.description || ''}
              </figcaption>
            </figure>
          )
        }
        return (
          <div className="hist-sub" key={visual.id}>
            图示（{visual.kind}）：{visual.description || visual.url}
          </div>
        )
      })}
    </article>
  )
}

function FollowupBlock({ entry, streaming }: { entry: FollowupEntry; streaming: boolean }) {
  return (
    <article className="entry entry-followup" data-entry={entry.id}>
      <div className="entry-meta">
        <span>追问</span>
        <span className="sep">·</span>
        <span>{followupStageLabel(entry.stage)}</span>
      </div>
      <div className="qa-question">
        <span className="who">你问</span>
        {entry.question}
      </div>
      <div className="qa-answer">
        <span className="who">老师回答</span>
        <Markdown text={entry.answer} streaming={streaming} className="prose" />
      </div>
    </article>
  )
}

function ExampleBlock({ entry }: { entry: ExampleEntry }) {
  const vm = entry.self_check ? verdictMeta(entry.self_check.verdict) : null
  return (
    <article className="entry entry-example">
      <div className="entry-meta">
        <span>例题</span>
        <span className="sep">·</span>
        <span>{entry.skipped ? '已看解答' : '已提交自检'}</span>
      </div>
      <div className="hist">
        <div className="hist-head">
          <span className="label">Worked example</span>
          <span className="badge neutral">不计入掌握度</span>
          {vm ? (
            <span className={`badge ${vm.badge}`}>{vm.label}</span>
          ) : (
            <span className="badge neutral">{entry.skipped ? '已跳过自检' : '未自检'}</span>
          )}
        </div>
        <p className="hist-stem">{entry.stem}</p>
        {!entry.skipped && entry.submitted ? (
          <div className="hist-sub">
            <b>你的作答：</b>
            <SubmissionView input={entry.input} submitted={entry.submitted} />
          </div>
        ) : null}
        {entry.self_check ? (
          <div className="hist-sub" style={{ marginTop: 6 }}>
            <span className={`badge ${vm?.badge ?? 'neutral'}`}>{vm?.label ?? ''}</span>{' '}
            {entry.self_check.detail || ''}
          </div>
        ) : null}
        {entry.skipped ? (
          <div className="hist-sub" style={{ marginTop: 6, color: 'var(--muted)' }}>
            已跳过自检，直接查看解答。
          </div>
        ) : null}
        <div className="solution-box">
          <b>解答：</b>
          <Markdown text={entry.solution?.text ?? ''} />
        </div>
        <ol className="steps">
          {(entry.solution?.steps ?? []).map((step, idx) => (
            <li key={idx}>{step}</li>
          ))}
        </ol>
      </div>
    </article>
  )
}

function GradedBlock({ entry }: { entry: PracticeEntry | ReviewEntry }) {
  const vm = verdictMeta(entry.verdict)
  const isPractice = entry.kind === 'practice'
  const attemptBadge = entry.attempt ? (
    <span className="badge neutral">
      第 {entry.attempt.current}/{entry.attempt.max} 次作答
    </span>
  ) : null
  const hints = isPractice ? entry.hints : undefined
  const hintLevel = isPractice ? entry.hint_level : 0
  return (
    <article className={`entry entry-${entry.kind}`}>
      <div className="entry-meta">
        <span>{isPractice ? '练习' : '复习'}</span>
        <span className="sep">·</span>
        <span>已提交</span>
      </div>
      <div className="hist">
        <div className="hist-head">
          <span className="label">{isPractice ? 'Practice' : 'Review'}</span>
          <span className={`badge ${vm.badge}`}>{vm.label}</span>
          {attemptBadge}
          {isPractice && entry.verdict === 'correct' ? (
            <span className="badge neutral">
              {supportLabels[entry.support ?? 'unknown'] ?? supportLabels.unknown}
            </span>
          ) : null}
          {isPractice && hintLevel > 0 ? (
            <span className="badge neutral">用过 {hintLevel} 级提示</span>
          ) : null}
        </div>
        <p className="hist-stem">{entry.stem}</p>
        <SubmissionView input={entry.input} submitted={entry.submitted} />
        {entry.detail && entry.detail !== entry.feedback ? (
          <div className="ask-hint">
            <b>细节：</b>
            {entry.detail}
          </div>
        ) : null}
        <div className="hist-sub">
          <Markdown text={entry.feedback} />
        </div>
        {hints && hints.length > 0 ? (
          <div className="hist-sub" style={{ marginTop: 6, color: 'var(--muted)' }}>
            提示记录：{hints.map((h) => `Lv.${h.level} ${h.text}`).join(' · ')}
          </div>
        ) : null}
      </div>
    </article>
  )
}

function SummaryBlock({ entry }: { entry: SummaryEntry }) {
  return (
    <article className="entry entry-summary">
      <div className="entry-meta">
        <span>总结</span>
      </div>
      <div className="hist">
        <div className="hist-sub">
          <Markdown text={entry.text} />
        </div>
      </div>
    </article>
  )
}

function renderEntry(entry: TimelineEntry, streaming: boolean, key: string, onZoom: TimelineProps['onZoom']) {
  switch (entry.kind) {
    case 'explain':
      return <ExplainBlock onZoom={onZoom} key={key} entry={entry} streaming={streaming} />
    case 'followup':
      return <FollowupBlock key={key} entry={entry} streaming={streaming} />
    case 'example':
      return <ExampleBlock key={key} entry={entry} />
    case 'practice':
    case 'review':
      return <GradedBlock key={key} entry={entry} />
    case 'summary':
      return <SummaryBlock key={key} entry={entry} />
    default:
      // Unknown timeline entry kinds are ignored (contract fallback).
      return null
  }
}

export function Timeline({ snapshot, state, onHistoryChange, scrollRef, onZoom }: TimelineProps) {
  const stickRef = useRef(true)

  const handleScroll = () => {
    const el = scrollRef.current
    if (!el) return
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 4
    onHistoryChange(!stickRef.current)
  }

  useEffect(() => {
    onHistoryChange(false)
    stickRef.current = true
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [snapshot.lesson_id, onHistoryChange, scrollRef])

  useLayoutEffect(() => {
    const el = scrollRef.current
    if (!el) return
    if (stickRef.current) {
      el.scrollTop = el.scrollHeight
    }
  }, [snapshot.timeline, state.streams, state.streamOrder, snapshot.prompt, scrollRef])

  const existingIds = new Set(snapshot.timeline.map((e) => e.id))
  const placeholders: Array<{ entry: ExplainEntry | FollowupEntry; streaming: boolean }> = []
  const kps = snapshot.progress.kps

  for (const streamId of state.streamOrder) {
    const record = state.streams[streamId]
    if (!record) continue
    const header = record.header
    if (header.kind === 'explain') {
      if (existingIds.has(header.entry_id)) continue
      const entry: ExplainEntry = {
        id: header.entry_id,
        at_ms: snapshot.server_time_ms,
        kind: 'explain',
        kp_id: header.kp_id ?? 'kp_1',
        kp_title: header.kp_title ?? kpTitleOf(kps, header.kp_id ?? 'kp_1'),
        segment_id: header.segment?.id ?? '',
        segment_index: header.segment?.index ?? 1,
        segment_total: header.segment?.total ?? 1,
        title: header.segment?.title,
        goal: header.segment?.goal,
        text: record.text,
        visuals: header.visuals ?? [],
        equations: header.equations ?? [],
      }
      placeholders.push({ entry, streaming: !record.ended })
    } else if (header.kind === 'followup') {
      if (existingIds.has(header.entry_id)) continue
      const entry: FollowupEntry = {
        id: header.entry_id,
        at_ms: snapshot.server_time_ms,
        kind: 'followup',
        question: header.question ?? '',
        answer: record.text,
        stage: header.stage ?? 'explain',
        kp_id: header.kp_id,
      }
      placeholders.push({ entry, streaming: !record.ended })
    }
  }

  // Old logs (and older server snapshots) attached KP-level formulas/visuals to every
  // explain segment. Show each one only once per KP so the same formula is not
  // repeated under every block.
  const seenEquations = new Set<string>()
  const seenVisuals = new Set<string>()
  const uniqueAssets = (entry: TimelineEntry): TimelineEntry => {
    if (entry.kind !== 'explain') return entry
    const equations = (entry.equations ?? []).filter((eq) => {
      const key = `${entry.kp_id}:${eq.text}`
      if (seenEquations.has(key)) return false
      seenEquations.add(key)
      return true
    })
    const visuals = (entry.visuals ?? []).filter((visual) => {
      const key = `${entry.kp_id}:${visual.id}`
      if (seenVisuals.has(key)) return false
      seenVisuals.add(key)
      return true
    })
    return { ...entry, equations, visuals }
  }
  const timelineEntries = snapshot.timeline.map(uniqueAssets)
  const streamPlaceholders = placeholders.map(({ entry, streaming }) => ({
    entry: uniqueAssets(entry),
    streaming,
  }))

  const prompt = snapshot.prompt
  const reviewPrompt =
    prompt &&
    (prompt.kind === 'question' || prompt.kind === 'feedback') &&
    prompt.stage === 'review'
      ? prompt
      : null
  const reviewTotal = reviewPrompt?.progress?.total

  const streamingActive = state.busy === 'streaming'

  return (
    <section className="timeline" ref={scrollRef} onScroll={handleScroll} aria-label="课堂时间线">
      <div className="timeline-inner">
        {reviewPrompt ? (
          <article className="entry entry-review-intro">
            <div className="hist">
              <div className="hist-head">
                <span className="label">Review</span>
                <span className="badge blue">诊断题 · 不计掌握度</span>
              </div>
              <div className="hist-sub">
                上节回顾 · 先做 {reviewTotal ?? 2} 道诊断题，不计入掌握度
              </div>
            </div>
          </article>
        ) : null}
        <div className="timeline-divider">
          {streamingActive ? '正在上课' : '本节课 · 课堂时间线'}
        </div>
        {timelineEntries.length === 0 && streamPlaceholders.length === 0 ? (
          <p className="prose timeline-empty">打开本节课后，老师的讲解会出现在这里。</p>
        ) : null}
        {timelineEntries.map((entry) => renderEntry(entry, false, entry.id, onZoom))}
        {streamPlaceholders.map(({ entry, streaming }) =>
          entry.kind === 'explain' ? (
            <ExplainBlock onZoom={onZoom} key={`stream-${entry.id}`} entry={entry} streaming={streaming} />
          ) : entry.kind === 'followup' ? (
            <FollowupBlock key={`stream-${entry.id}`} entry={entry} streaming={streaming} />
          ) : null,
        )}
      </div>
    </section>
  )
}
