import type { ReactNode } from 'react'
import type {
  FeedbackPrompt,
  Prompt,
  QuestionPrompt,
  Snapshot,
} from '../api/contract'
import { kpTitleOf, stageName, verdictMeta } from '../format'
import { Markdown } from '../markdown'
import type { Timing } from '../state/timing'
import { formatCountdown } from '../state/timing'
import type { LessonController } from '../state/useLessonController'
import type { LessonState } from '../state/lessonReducer'

const KNOWN_ACTION_IDS = new Set(['submit', 'question', 'hint', 'continue', 'retry', 'skip'])

function hasQuestionAction(prompt: Prompt | null): boolean {
  if (!prompt || prompt.kind === 'summary') return false
  return Array.isArray(prompt.actions) && prompt.actions.some((a) => a.id === 'question')
}

function kpLabelFor(snapshot: Snapshot, prompt: Prompt | null): string {
  const kps = snapshot.progress.kps
  let kpId: string | null = null
  if (prompt && (prompt.kind === 'question' || prompt.kind === 'continue')) {
    kpId = prompt.kp_id
  }
  if (!kpId) kpId = snapshot.progress.current_kp_id
  const kp = kps.find((k) => k.id === kpId) ?? kps.find((k) => k.status === 'current')
  if (kp) return `KP ${kp.ordinal} · ${kp.title}`
  if (snapshot.progress.chapter_complete) return '本章已完成'
  if (prompt && prompt.kind === 'continue' && prompt.kp_title) return prompt.kp_title
  return '课堂'
}

function allAnswerFieldsEmpty(prompt: QuestionPrompt, values: Record<string, string>): boolean {
  if (!prompt.input) return true
  if (prompt.input.kind === 'short_text') return !String(values.text ?? '').trim()
  if (prompt.input.kind === 'numeric') {
    const fields = prompt.input.fields ?? []
    if (fields.length === 0) return true
    return fields.every((f) => !String(values[f.key] ?? '').trim())
  }
  return true
}

function isSupportedInput(prompt: QuestionPrompt): boolean {
  return Boolean(prompt.input && (prompt.input.kind === 'numeric' || prompt.input.kind === 'short_text'))
}

function isStreamingFollowup(state: LessonState): boolean {
  if (state.busy !== 'streaming') return false
  if (state.inFlightAction?.type === 'question') return true
  return Object.values(state.streams).some((record) => record.header.kind === 'followup')
}

function DockBanners({
  state,
  controller,
}: {
  state: LessonState
  controller: LessonController
}) {
  const disabled = state.busy !== 'idle'
  return (
    <>
      {state.recoveryMessage ? (
        <div className="recovery-banner" role="status" aria-live="polite">
          <span className="spinner" aria-hidden="true" />
          {state.recoveryMessage}
        </div>
      ) : null}
      {state.inlineError ? (
        <div className="error-banner" role="alert" data-error-code={state.inlineError.error.code}>
          <div className="error-text">
            <b>
              {state.inlineError.error.code === 'invalid_input'
                ? '输入需要检查'
                : state.inlineError.error.code === 'version_conflict'
                  ? '进度已更新'
                  : '出了点问题'}
            </b>
            {state.inlineError.error.message}
          </div>
          <div className="error-actions">
            {state.inlineError.canRetry && state.inlineError.action ? (
              <button
                type="button"
                className="btn primary"
                onClick={controller.retryFailed}
                disabled={disabled}
              >
                重试
              </button>
            ) : null}
            <button
              type="button"
              className="btn secondary"
              onClick={controller.refreshState}
              disabled={disabled}
            >
              刷新状态
            </button>
          </div>
        </div>
      ) : null}
    </>
  )
}

function DockMeta({
  prompt,
  timing,
  kpLabel,
  kickerOverride,
  progressOverride,
}: {
  prompt: Prompt | null
  timing: Timing
  kpLabel: string
  kickerOverride?: string
  progressOverride?: string
}) {
  const reviewStage =
    prompt &&
    ((prompt.kind === 'question' && prompt.stage === 'review') ||
      (prompt.kind === 'feedback' && prompt.stage === 'review'))

  let kicker = '准备中'
  let progressText: string | null = null
  if (prompt) {
    if (prompt.kind === 'question') {
      kicker = stageName(prompt.stage)
      progressText = prompt.progress ? `第 ${prompt.progress.index} / ${prompt.progress.total} 题` : null
    } else if (prompt.kind === 'continue') {
      kicker = '讲解结束'
    } else if (prompt.kind === 'feedback') {
      kicker = prompt.stage === 'review' ? '复习反馈' : '判分反馈'
      progressText = prompt.progress ? `第 ${prompt.progress.index} / ${prompt.progress.total} 题` : null
    } else if (prompt.kind === 'summary') {
      kicker = '本节总结'
      progressText = '本节已结束'
    } else {
      kicker = '课堂'
    }
  }
  if (kickerOverride) kicker = kickerOverride
  const shownProgress = progressOverride ?? progressText

  return (
    <div className="dock-meta">
      <span className="kicker">{kicker}</span>
      <span className="kp">{kpLabel}</span>
      {shownProgress ? <span className="progress">{shownProgress}</span> : null}
      {reviewStage && timing.reviewDeadline ? (
        <span
          className={`review-countdown review-progress ${
            timing.reviewMs !== null && timing.reviewMs <= 0 ? 'zero' : ''
          }`}
          id="reviewCountdown"
        >
          {timing.reviewMs !== null && timing.reviewMs <= 0
            ? '复习时间到'
            : `复习剩余 ${formatCountdown(timing.reviewMs ?? 0)}`}
        </span>
      ) : null}
    </div>
  )
}

function AskBar({
  controller,
  streaming,
  showClose,
  placeholder,
}: {
  controller: LessonController
  streaming: boolean
  showClose: boolean
  placeholder?: string
}) {
  const { state } = controller
  const draft = state.form.askDraft
  const busy = state.busy !== 'idle'
  const sendDisabled = busy || streaming || draft.trim().length === 0
  return (
    <div className="ask-bar" id="askPanel">
      <div className="ask-field">
        <textarea
          data-ask
          aria-label="向老师提问"
          value={draft}
          placeholder={placeholder ?? '向老师提问，例如：为什么这里要除以时间？'}
          onChange={(event) => controller.setAskDraft(event.target.value)}
          disabled={state.busy === 'recovering'}
        />
        <div className="ask-hint">
          {streaming
            ? '老师正在讲解/回答中，本段结束后可以发送；草稿会保留。'
            : '提问不会提交答案，也不会影响判分；作答前的回答不会透露最终答案。'}
        </div>
      </div>
      <button
        type="button"
        className="btn primary"
        data-ask-send
        onClick={controller.sendAsk}
        disabled={sendDisabled}
      >
        {streaming ? '讲解中…' : '发送'}
      </button>
      {showClose ? (
        <button type="button" className="btn ghost" data-ask-close onClick={controller.closeAsk}>
          收起
        </button>
      ) : null}
    </div>
  )
}

function QuestionInput({
  prompt,
  values,
  onChange,
  disabled,
  invalidField,
}: {
  prompt: QuestionPrompt
  values: Record<string, string>
  onChange: (key: string, value: string) => void
  disabled: boolean
  invalidField?: string
}) {
  const spec = prompt.input
  if (!spec) return null
  if (spec.kind === 'short_text') {
    const invalid = invalidField === 'text'
    return (
      <textarea
        className={`textarea ${invalid ? 'invalid' : ''}`}
        data-value="text"
        aria-label="你的答案"
        aria-invalid={invalid || undefined}
        placeholder={spec.placeholder || '写下你的答案…'}
        maxLength={spec.max_length}
        value={values.text ?? ''}
        onChange={(event) => onChange('text', event.target.value)}
        disabled={disabled}
      />
    )
  }
  if (spec.kind === 'numeric') {
    const fields = spec.fields ?? []
    return (
      <div className="field-grid">
        {fields.map((field) => {
          const id = `f_${prompt.question_id}_${field.key}`.replace(/[^a-zA-Z0-9_-]/g, '_')
          const invalid = invalidField === field.key
          const value = values[field.key] ?? ''
          return (
            <div className="field" key={field.key}>
              <label htmlFor={id}>{field.label || field.key}</label>
              <div className={`input-shell ${invalid ? 'invalid' : ''}`}>
                <input
                  id={id}
                  data-value={field.key}
                  inputMode={field.input_mode === 'integer' ? 'numeric' : 'decimal'}
                  autoComplete="off"
                  value={value}
                  placeholder="—"
                  onChange={(event) => onChange(field.key, event.target.value)}
                  disabled={disabled}
                  aria-invalid={invalid || undefined}
                />
                <span className="unit">{field.unit ?? ''}</span>
              </div>
            </div>
          )
        })}
      </div>
    )
  }
  return (
    <div className="neutral-banner" role="note">
      暂不支持此题型（{spec.kind}）；无法提交。
    </div>
  )
}

function HintBox({ prompt }: { prompt: QuestionPrompt }) {
  if (prompt.stage !== 'practice') return null
  const hint = prompt.hint ?? (prompt.hints && prompt.hints.length ? prompt.hints[prompt.hints.length - 1] : null)
  if (!hint) return null
  return (
    <div className="hint-box">
      <span className="tag">Hint · Lv.{hint.level}</span>
      <span className="hint-text">
        <Markdown text={hint.text} />
      </span>
    </div>
  )
}

function FeedbackBody({ prompt }: { prompt: FeedbackPrompt }) {
  const vm = verdictMeta(prompt.verdict)
  const retryOffered = prompt.actions?.some((a) => a.id === 'retry')
  const retryNote =
    (prompt.verdict === 'needs_judge' || prompt.verdict === 'error') && retryOffered
      ? `重试会重新判分，不计入掌握度（${
          prompt.verdict === 'needs_judge' ? '无法自动判定' : '判分服务异常'
        }）。`
      : null
  return (
    <>
      <div className={`feedback-box ${vm.box}`}>
        <div>
          <div className="fb-title">{vm.label}</div>
          {prompt.detail ? <div className="ask-hint">{prompt.detail}</div> : null}
          <div className="fb-text">
            <Markdown text={prompt.feedback} />
          </div>
          {retryNote ? <div className="ask-hint">{retryNote}</div> : null}
          {prompt.mastery ? (
            <div className="mastery-line">
              掌握度 {prompt.mastery.level.toFixed(2)} / 阈值 {prompt.mastery.threshold.toFixed(2)} ·
              已计入 {prompt.mastery.evidence_n} 次首次作答 · 继续后按当前策略进入下一题或重讲
            </div>
          ) : null}
        </div>
      </div>
    </>
  )
}

function ActionRow({
  prompt,
  controller,
  disabled,
  submitDisabled,
  askOpen,
}: {
  prompt: Prompt
  controller: LessonController
  disabled: boolean
  submitDisabled?: boolean
  askOpen?: boolean
}) {
  const actions = prompt.kind === 'summary' ? [] : (prompt.actions ?? [])
  return (
    <div className="actions">
      {actions.map((action, idx) => {
        if (!KNOWN_ACTION_IDS.has(action.id)) return null
        const isSubmit = action.id === 'submit'
        const isQuestion = action.id === 'question'
        const variant =
          action.variant === 'primary' ? 'primary' : action.variant === 'secondary' ? 'secondary' : 'ghost'
        const isDisabled = disabled || (isSubmit && Boolean(submitDisabled))
        return (
          <button
            key={`${action.id}-${idx}`}
            type="button"
            className={`btn ${variant}`}
            data-action={action.id}
            disabled={isDisabled}
            aria-expanded={isQuestion ? Boolean(askOpen) : undefined}
            aria-controls={isQuestion ? 'askPanel' : undefined}
            onClick={() => controller.performAction(action.id)}
          >
            {action.label}
          </button>
        )
      })}
    </div>
  )
}

function ExpiredBanner({ expiredKind }: { expiredKind: string }) {
  const text =
    expiredKind === 'review'
      ? '复习时间到'
      : expiredKind === 'lesson'
        ? '本节时间已到'
        : '本节课已失效'
  return (
    <div className="expired-banner" role="alert">
      <span>{text}</span>
      <span className="banner-note">不会自动提交；点击右侧按钮结算当前状态。</span>
    </div>
  )
}

function ExpiredDock({
  controller,
  snapshot,
  prompt,
  timing,
  kpLabel,
}: {
  controller: LessonController
  snapshot: Snapshot
  prompt: Prompt | null
  timing: Timing
  kpLabel: string
}) {
  const { state } = controller
  const busy = state.busy !== 'idle'
  const expiredKind = timing.expiredKind
  if (snapshot.status === 'expired') {
    return (
      <>
        <DockMeta
          prompt={prompt}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride="已失效"
        />
        <div className="expired-banner" role="alert">
          <span>本节课已失效</span>
          <span className="banner-note">请返回开课页重新开始。</span>
        </div>
        <div className="actions">
          <span className="spacer" />
          <button type="button" className="btn primary" onClick={controller.returnToOpenScreen}>
            返回开课页
          </button>
        </div>
      </>
    )
  }
  const settleLabel =
    expiredKind === 'review' ? '跳过剩余复习，进入本章讲解' : '查看本节总结'
  const streaming = state.busy === 'streaming'
  const disabled = busy
  const inputsDisabled = true
  const invalidField = state.inlineError?.field

  return (
    <div className={streaming ? 'streaming-dock' : undefined}>
      {prompt ? (
        <DockMeta
          prompt={prompt}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride={expiredKind === 'review' ? '复习' : undefined}
        />
      ) : (
        <div className="dock-meta">
          <span className="kicker">本节</span>
          <span className="kp">{kpLabel}</span>
        </div>
      )}
      <ExpiredBanner expiredKind={expiredKind ?? ''} />
      {prompt?.kind === 'question' ? (
        <>
          <h2 className="dock-stem">{prompt.stem}</h2>
          <HintBox prompt={prompt} />
          <QuestionInput
            prompt={prompt}
            values={state.form.values}
            onChange={controller.setFieldValue}
            disabled={inputsDisabled}
            invalidField={invalidField}
          />
        </>
      ) : null}
      {prompt?.kind === 'feedback' ? <FeedbackBody prompt={prompt} /> : null}
      {prompt?.kind === 'continue' ? (
        <h2 className="dock-stem">这一段讲完了。继续下一段？</h2>
      ) : null}
      {!prompt ? (
        <p className="streaming-note">
          本节课时间已到。点击下方按钮生成本节总结，不会自动提交任何内容。
        </p>
      ) : null}
      <div className="actions">
        <span className="spacer" />
        <button
          type="button"
          className="btn primary"
          data-action="continue"
          onClick={controller.settleExpired}
          disabled={disabled}
        >
          {streaming ? '正在结算…' : settleLabel}
        </button>
      </div>
    </div>
  )
}

function SummaryDock({
  controller,
  snapshot,
  prompt,
  timing,
  kpLabel,
}: {
  controller: LessonController
  snapshot: Snapshot
  prompt: Prompt
  timing: Timing
  kpLabel: string
}) {
  if (prompt.kind !== 'summary') return null
  const { state } = controller
  const kps = snapshot.progress.kps
  const covered = (prompt.covered_kp_ids ?? []).map((id) => kpTitleOf(kps, id)).join('、') || '无'
  const weak = (prompt.weak_kp_ids ?? []).map((id) => kpTitleOf(kps, id)).join('、') || '无'
  const busy = state.busy !== 'idle'
  const opening = state.openingNext
  let nextHtml: ReactNode = null
  if (prompt.next && prompt.next.kind === 'chapter_complete') {
    nextHtml = (
      <>
        <div className="actions">
          <span className="spacer" />
          <button type="button" className="btn primary" disabled>
            {prompt.next.label}
          </button>
        </div>
        <div className="ask-hint" style={{ textAlign: 'right' }}>
          本章已完成，无需再开新节。
        </div>
      </>
    )
  } else if (prompt.next && prompt.next.kind === 'next_lesson') {
    nextHtml = (
      <div className="actions">
        <span className="spacer" />
        <button
          type="button"
          className="btn primary"
          data-action="next_lesson"
          onClick={controller.nextLesson}
          disabled={busy || opening}
        >
          {opening ? '正在开始下一节…' : prompt.next.label}
        </button>
      </div>
    )
  } else {
    nextHtml = <div className="ask-hint">本节已结束。</div>
  }
  return (
    <>
      <DockMeta
        prompt={prompt}
        timing={timing}
        kpLabel={kpLabel}
        progressOverride={prompt.chapter_complete ? '本章已完成' : '本节已结束'}
      />
      <div className="dock-stem">
        <Markdown text={prompt.text} />
      </div>
      <div className="summary-grid">
        <div className="summary-cell">
          <div className="k">本节覆盖</div>
          <div className="v">{covered}</div>
        </div>
        <div className="summary-cell">
          <div className="k">需要复习</div>
          <div className="v">{weak}</div>
        </div>
      </div>
      {nextHtml}
    </>
  )
}

export function Dock({ controller }: { controller: LessonController }) {
  const { state, timing } = controller
  const snapshot = state.snapshot
  if (!snapshot) return null
  const prompt = snapshot.prompt
  const busy = state.busy
  const streaming = busy === 'streaming'
  const recovering = busy === 'recovering'
  const openingNext = state.openingNext
  const disabledAll = busy !== 'idle' || openingNext
  const kpLabel = kpLabelFor(snapshot, prompt)

  let content: ReactNode

  if (snapshot.status === 'expired') {
    content = (
      <ExpiredDock
        controller={controller}
        snapshot={snapshot}
        prompt={prompt}
        timing={timing}
        kpLabel={kpLabel}
      />
    )
  } else if (prompt && prompt.kind === 'summary') {
    content = (
      <SummaryDock
        controller={controller}
        snapshot={snapshot}
        prompt={prompt}
        timing={timing}
        kpLabel={kpLabel}
      />
    )
  } else if (timing.expiredKind) {
    content = (
      <ExpiredDock
        controller={controller}
        snapshot={snapshot}
        prompt={prompt}
        timing={timing}
        kpLabel={kpLabel}
      />
    )
  } else if (!prompt) {
    content = (
      <div className="streaming-dock">
        <DockMeta
          prompt={null}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride={streaming ? '正在讲解' : '准备中'}
          progressOverride={streaming ? '可先写下问题' : undefined}
        />
        <p className="streaming-note">
          {streaming
            ? '老师正在讲解这一段。你可以先打字，流式结束后发送按钮会恢复；现在不能提交。'
            : '老师正在准备本节内容…'}
        </p>
        {streaming ? (
          <AskBar
            controller={controller}
            streaming
            showClose={false}
            placeholder="先写下你的问题…"
          />
        ) : null}
      </div>
    )
  } else if (prompt.kind === 'question') {
    const question = prompt
    const supported = isSupportedInput(question)
    const empty = allAnswerFieldsEmpty(question, state.form.values)
    const submitDisabled = !supported || empty
    const followupStreaming = isStreamingFollowup(state)
    const inputsDisabled = recovering || snapshot.status !== 'active'
    const invalidField = state.inlineError?.field
    const showAsk = state.form.askOpen && hasQuestionAction(question)
    content = (
      <div className={streaming ? 'streaming-dock' : undefined}>
        <DockMeta
          prompt={question}
          timing={timing}
          kpLabel={kpLabel}
          progressOverride={followupStreaming ? '老师正在回答你的追问…' : undefined}
        />
        {streaming ? (
          <p className="streaming-note">
            {followupStreaming
              ? '老师正在回答你的追问；答案输入框仍可编辑，回答完会回到当前题目并保留已填内容。'
              : '老师正在处理，请稍候；答案输入框仍可编辑。'}
          </p>
        ) : null}
        <h2 className="dock-stem">{question.stem}</h2>
        {!supported ? (
          <div className="ask-hint" style={{ marginBottom: 8 }}>
            暂不支持此题型，提交按钮已禁用。
          </div>
        ) : null}
        <HintBox prompt={question} />
        <QuestionInput
          prompt={question}
          values={state.form.values}
          onChange={controller.setFieldValue}
          disabled={inputsDisabled}
          invalidField={invalidField}
        />
        <ActionRow
          prompt={question}
          controller={controller}
          disabled={disabledAll}
          submitDisabled={submitDisabled}
          askOpen={state.form.askOpen}
        />
        {showAsk ? (
          <AskBar
            controller={controller}
            streaming={streaming}
            showClose={!streaming}
            placeholder={followupStreaming ? '老师正在回答，请稍候…' : undefined}
          />
        ) : null}
      </div>
    )
  } else if (prompt.kind === 'continue') {
    const showAsk = hasQuestionAction(prompt) && (state.form.askOpen || streaming)
    content = (
      <div className={streaming ? 'streaming-dock' : undefined}>
        <DockMeta
          prompt={prompt}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride={streaming ? '正在讲解' : undefined}
          progressOverride={streaming ? '可先写下问题' : undefined}
        />
        {streaming ? (
          <p className="streaming-note">
            老师正在讲解这一段。你可以先打字，流式结束后发送按钮会恢复；现在不能提交。
          </p>
        ) : null}
        <h2 className="dock-stem">这一段讲完了。继续下一段？</h2>
        <ActionRow
          prompt={prompt}
          controller={controller}
          disabled={disabledAll}
          askOpen={state.form.askOpen}
        />
        {showAsk ? (
          <AskBar
            controller={controller}
            streaming={streaming}
            showClose={!streaming && state.form.askOpen}
            placeholder={streaming ? '先写下你的问题…' : undefined}
          />
        ) : null}
      </div>
    )
  } else if (prompt.kind === 'feedback') {
    const feedback = prompt
    const isReview = feedback.stage === 'review'
    const followupStreaming = isStreamingFollowup(state)
    const showAsk = state.form.askOpen && hasQuestionAction(feedback)
    content = (
      <div className={streaming ? 'streaming-dock' : undefined}>
        <DockMeta
          prompt={feedback}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride={followupStreaming ? '正在回答追问' : undefined}
          progressOverride={followupStreaming ? '老师正在回答…' : undefined}
        />
        {streaming ? (
          <p className="streaming-note">
            {followupStreaming ? '老师正在回答，回答完会回到当前反馈。' : '老师正在处理，请稍候。'}
          </p>
        ) : null}
        <FeedbackBody prompt={feedback} />
        {isReview ? (
          <div className="ask-hint" style={{ marginBottom: 8 }}>
            复习题不计入掌握度；反馈后可继续或向老师提问。
          </div>
        ) : null}
        <ActionRow
          prompt={feedback}
          controller={controller}
          disabled={disabledAll}
          askOpen={state.form.askOpen}
        />
        {showAsk ? (
          <AskBar
            controller={controller}
            streaming={streaming}
            showClose={!streaming}
            placeholder={followupStreaming ? '老师正在回答，请稍候…' : undefined}
          />
        ) : null}
      </div>
    )
  } else {
    const unknownKind = (prompt as { kind?: string }).kind ?? 'unknown'
    content = (
      <div className="streaming-dock">
        <DockMeta
          prompt={null}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride="提示"
        />
        <p className="streaming-note">暂不支持此交互类型（{unknownKind}）。</p>
      </div>
    )
  }

  return (
    <section className="dock" id="dock" aria-label="当前交互区">
      <DockBanners state={state} controller={controller} />
      {content}
    </section>
  )
}
