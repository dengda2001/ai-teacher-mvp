import { ReadingPace, type ReadingControls } from './ReadingPace'
import { LessonSummary } from './LessonSummary'
import { LessonAction } from './LessonAction'
import { buildStudentInput, partKey, partValues } from '../state/studentInput'
import type { ReactNode } from 'react'
import type {
  FeedbackPrompt,
  Prompt,
  QuestionPrompt,
  Snapshot,
} from '../api/contract'
import { stageName, verdictMeta } from '../format'
import { Markdown } from '../markdown'
import type { Timing } from '../state/timing'
import { formatCountdown } from '../state/timing'
import type { LessonController } from '../state/useLessonController'
import type { LessonState } from '../state/lessonReducer'

const KNOWN_ACTION_IDS = new Set([
  'submit',
  'question',
  'hint',
  'continue',
  'retry',
  'skip',
  'rephrase',
  'check_step',
])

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

function isSupportedInput(prompt: QuestionPrompt): boolean {
  return Boolean(prompt.input && (prompt.input.kind === 'numeric' || prompt.input.kind === 'short_text' || prompt.input.kind === 'multi_part'))
}

function isStreamingFollowup(state: LessonState): boolean {
  if (state.busy !== 'streaming') return false
  if (
    state.inFlightAction?.type === 'question' ||
    state.inFlightAction?.type === 'rephrase' ||
    state.inFlightAction?.type === 'check_step'
  ) {
    return true
  }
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
  if (spec.kind === 'multi_part') {
    return (
      <div className="written-fields">
        <div className="ask-hint">至少答一问，未答的小问得 0 分。数值小问需填完该问所有字段。</div>
        {spec.parts.map((part, index) => {
          const { id, input } = part
          const draft = partValues(part, values)
          const update = (key: string, value: string) => onChange(partKey(id, key), value)
          return (
            <fieldset key={id} className="answer-part" aria-invalid={invalidField === id || undefined}>
              <legend>{part.label}（{part.marks} 分）</legend>
              {input.kind === 'choice' ? (
                <>
                  <div className="ask-hint">{input.multiple ? '多选' : '单选'}</div>
                  {input.options.map(option => (
                    <label key={option.id}>
                      <input
                        type={input.multiple ? 'checkbox' : 'radio'}
                        name={partKey(prompt.question_id, id)}
                        checked={Boolean(draft[option.id])}
                        disabled={disabled}
                        onChange={event => {
                          if (!input.multiple) {
                            for (const other of input.options) {
                              if (draft[other.id]) update(other.id, '')
                            }
                          }
                          update(option.id, event.target.checked ? '1' : '')
                        }}
                      />
                      {option.label}
                    </label>
                  ))}
                  {!input.multiple && Object.values(draft).some(Boolean) && (
                    <button type="button" className="btn ghost" disabled={disabled}
                      onClick={() => input.options.forEach(o => update(o.id, ''))}>清除选择</button>
                  )}
                </>
              ) : (
                <QuestionInput
                  prompt={{ ...prompt, question_id: prompt.question_id + '_' + index, input }}
                  values={draft}
                  onChange={update}
                  disabled={disabled}
                />
              )}
            </fieldset>
          )
        })}
      </div>
    )
  }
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
                  inputMode="text"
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
        {spec.written?.length ? (
          <div className="written-fields">
            <div className="ask-hint">数值必填。只提交计算结果最多得部分分，每段文字限 1000 字符。</div>
            {spec.written.map(({ key, label }) => (
              <label className="field" key={key}>
                <span>{label}</span>
                <textarea
                  className={`textarea ${invalidField === key ? 'invalid' : ''}`}
                  data-value={key}
                  aria-invalid={invalidField === key || undefined}
                  maxLength={1000}
                  value={values[key] ?? ''}
                  onChange={(event) => onChange(key, event.target.value)}
                  disabled={disabled}
                />
              </label>
            ))}
          </div>
        ) : null}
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
  return (
    <>
      <div className={`feedback-box ${vm.box}`}>
        <div>
          <div className="fb-title">{vm.label}</div>
          {prompt.detail && prompt.detail !== prompt.feedback ? <div className="ask-hint">{prompt.detail}</div> : null}
          <div className="fb-text">
            <Markdown text={prompt.feedback} />
          </div>
          {prompt.clarification ? (
            <p className="ask-hint">{prompt.clarification}</p>
          ) : null}
          {prompt.known?.length || prompt.next_step ? (
            <div className="feedback-guidance">
              {prompt.known?.length ? (
                <div className="guidance-block">
                  <div className="guidance-label">已会内容</div>
                  <ul className="guidance-list">
                    {prompt.known.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {prompt.next_step ? (
                <div className="guidance-block next">
                  <div className="guidance-label">下一步</div>
                  <div className="guidance-step">{prompt.next_step}</div>
                </div>
              ) : null}
            </div>
          ) : prompt.mastery && prompt.verdict === 'correct' && prompt.support ? (
            <div className="mastery-line">
              {{
                independent: '这道题你首次作答就独立答对了。',
                unknown: '这道题答对了，帮助情况未知。',
                hint: '你用提示做对了。下次试试独立完成。',
                question: '你在提问后答对了。可以再试一道新题。',
                repeat: '这次做对了，换一道题再验证一下。',
              }[prompt.support]}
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
            {isQuestion && prompt.kind === 'feedback' && prompt.clarification
              ? '补充思路 / 问老师'
              : action.label}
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
  const busy = state.busy !== 'idle'
  const opening = state.openingNext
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
      <LessonSummary prompt={prompt} kps={snapshot.progress.kps} />
      <div className="actions">
        <button type="button" className="btn ghost" disabled={busy || opening} onClick={controller.returnToOpenScreen}>
          {prompt.next?.kind === 'remedial' ? '稍后再学' : '返回目录'}
        </button>
        <span className="spacer" />
        <LessonAction next={prompt.next} busy={busy || opening} onOpen={controller.nextLesson} />
      </div>
    </>
  )
}

function Regrades({ snapshot, controller }: { snapshot: Snapshot; controller: LessonController }) {
  const practices = snapshot.timeline.filter(entry => entry.kind === 'practice')
  return snapshot.regrades?.map(result => {
    const index = practices.findIndex(entry =>
      entry.question_id === result.question_id && entry.attempt?.current === result.attempt,
    )
    if (result.status === 'graded' && snapshot.status === 'active') return null
    return (
      <div className="ask-hint" key={result.submission_id}>
        <b>{index < 0 ? '练习' : `练习 ${index + 1}`} · 第 {result.attempt} 次作答 </b>
        {result.status === 'pending' ? (
          <button
            type="button"
            className="btn secondary"
            disabled={controller.state.busy !== 'idle' || !!snapshot.in_progress_turn_id}
            onClick={() => controller.regrade(result.submission_id)}
          >重判原答</button>
        ) : result.feedback}
      </div>
    )
  })
}

export function Dock({ controller, ...reading }: { controller: LessonController } & ReadingControls) {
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
    const fields = question.input?.kind === 'numeric' ? question.input.fields ?? [] : []
    const missing = fields.filter((field) => !state.form.values[field.key]?.trim())
    const submitDisabled = !supported || !buildStudentInput(question, state.form.values)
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
        {fields.length > 0 ? (
          <div className="ask-hint" aria-live="polite">
            {missing.length > 0 && missing.length < fields.length
              ? '还需填写 ' + missing.map((field) => field.label || field.key).join('、')
              : '直接写数字或算式就行，例如 2*3*2。单位已标在右侧，可以省略。'}
          </div>
        ) : null}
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
    const followupStreaming = isStreamingFollowup(state)
    const showAsk = hasQuestionAction(prompt) && (state.form.askOpen || streaming)
    content = (
      <div className={streaming ? 'streaming-dock' : undefined}>
        <DockMeta
          prompt={prompt}
          timing={timing}
          kpLabel={kpLabel}
          kickerOverride={streaming ? '正在讲解' : undefined}
          progressOverride={
            followupStreaming ? '老师正在回答你的追问…' : streaming ? '可先写下问题' : undefined
          }
        />
        {streaming ? (
          <p className="streaming-note">
            {followupStreaming
              ? '老师正在回答你的追问；草稿会保留，回答完会回到这一段。'
              : '老师正在讲解这一段。你可以先打字，流式结束后发送按钮会恢复；现在不能提交。'}
          </p>
        ) : null}
        {(!disabledAll || state.inFlightAction?.type === 'rephrase') && (
          <ReadingPace controller={controller} snapshot={snapshot} {...reading} />
        )}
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
            placeholder={followupStreaming ? '老师正在回答，请稍候…' : feedback.clarification ? '写下你刚才怎么算的，或直接提问…' : undefined}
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
      <Regrades controller={controller} snapshot={snapshot} />
      {content}
    </section>
  )
}
