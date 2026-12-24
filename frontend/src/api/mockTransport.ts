/**
 * Scripted mock transport for the student frontend.
 *
 * Enabled with `VITE_API_MODE=mock` or `?mock=1` (add `&reset=1` to clear persisted mock state,
 * `&scenario=summary|remedial|review|complete|error|expired|review-expired|unsupported` to pick a flow).
 *
 * The mock is driven by copies of the finalized JSONL fixtures under `src/mocks/fixtures/`,
 * simulates the pure-JSON open-lesson response, SSE turn streams (with chunked deltas),
 * idempotent replay, version conflicts, single-flight conflicts, review feedback gate,
 * streaming error + retry, and expiry settlement. It stores its state in localStorage
 * (`ait:mock:v1`) so page refresh / GET state recovery behave like the real server.
 */

import type {
  ActionType,
  ApiError,
  ContinuePrompt,
  Deadline,
  ErrorEvent,
  ExampleEntry,
  ExplainEntry,
  FeedbackPrompt,
  FollowupEntry,
  KpProgressView,
  LessonEndReason,
  LessonStatus,
  MeResponse,
  OpenLessonRequest,
  OpenLessonResponse,
  PracticeEntry,
  Prompt,
  QuestionPrompt,
  ReviewEntry,
  Snapshot,
  StreamHeader,
  StudentAction,
  SummaryEntry,
  SummaryPrompt,
  TimelineEntry,
  TurnCompletedEvent,
  TurnEvent,
  Verdict,
} from './contract'
import raw01 from '../mocks/fixtures/01-open-lesson-explain.jsonl?raw'
import raw02 from '../mocks/fixtures/02-example-skip-to-practice.jsonl?raw'
import raw03 from '../mocks/fixtures/03-practice-submit-feedback.jsonl?raw'
import raw04 from '../mocks/fixtures/04-followup-during-practice.jsonl?raw'
import raw05 from '../mocks/fixtures/05-hint.jsonl?raw'
import raw06 from '../mocks/fixtures/06-error-retryable.jsonl?raw'
import raw07 from '../mocks/fixtures/07-review-question.jsonl?raw'
import raw08 from '../mocks/fixtures/08-example-submit-self-check.jsonl?raw'
import raw09 from '../mocks/fixtures/09-chapter-complete-summary.jsonl?raw'
import raw10 from '../mocks/fixtures/10-review-submit-feedback.jsonl?raw'
import { ApiError as HttpApiError, abortError } from './http'
import type { LessonTransport, TurnHandlers } from './transport'

// ---------------------------------------------------------------------------
// Fixture loading helpers
// ---------------------------------------------------------------------------

interface ParsedFixture {
  events: TurnEvent[]
  turns: TurnEvent[][]
  lastSnapshot: Snapshot
}

function parseFixture(raw: string): ParsedFixture {
  const events = raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line) => JSON.parse(line) as TurnEvent)
  const turns: TurnEvent[][] = []
  let current: TurnEvent[] | null = null
  for (const event of events) {
    if (event.type === 'turn_started') {
      if (current) turns.push(current)
      current = [event]
    } else if (!current) {
      turns.push([event])
    } else {
      current.push(event)
      if (event.type === 'turn_completed') {
        turns.push(current)
        current = null
      }
    }
  }
  if (current) turns.push(current)
  let lastSnapshot: Snapshot | null = null
  for (const event of events) {
    if (event.type === 'turn_completed') lastSnapshot = event.snapshot
  }
  if (!lastSnapshot) throw new Error('fixture without snapshot')
  return { events, turns, lastSnapshot }
}

const F = {
  f01: parseFixture(raw01),
  f02: parseFixture(raw02),
  f03: parseFixture(raw03),
  f04: parseFixture(raw04),
  f05: parseFixture(raw05),
  f06: parseFixture(raw06),
  f07: parseFixture(raw07),
  f08: parseFixture(raw08),
  f09: parseFixture(raw09),
  f10: parseFixture(raw10),
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function streamInfoFromTurn(turn: TurnEvent[]): { header: StreamHeader; text: string } | null {
  const started = turn.find((e): e is Extract<TurnEvent, { type: 'stream_started' }> => e.type === 'stream_started')
  if (!started) return null
  const text = turn
    .filter((e): e is Extract<TurnEvent, { type: 'stream_delta' }> => e.type === 'stream_delta')
    .filter((e) => e.stream_id === started.stream.stream_id)
    .map((e) => e.text)
    .join('')
  return { header: clone(started.stream), text }
}

function promptFromTurn(turn: TurnEvent[]): Prompt | null {
  for (let i = turn.length - 1; i >= 0; i -= 1) {
    const event = turn[i]
    if (event.type === 'turn_completed') return event.snapshot.prompt ? clone(event.snapshot.prompt) : null
  }
  return null
}

function errorFromTurn(turn: TurnEvent[]): ApiError | null {
  const err = turn.find((e): e is ErrorEvent => e.type === 'error')
  return err ? clone(err.error) : null
}

// Extracted fixture content (cloned on use so fixtures stay immutable).
const EXPLAIN_1 = streamInfoFromTurn(F.f01.turns[0])!
const EXPLAIN_2 = streamInfoFromTurn(F.f02.turns[1] ?? F.f02.turns[0])!
const CONTINUE_1 = promptFromTurn(F.f01.turns[0]) as ContinuePrompt
const EXAMPLE_PROMPT = promptFromTurn(F.f02.turns[1]) as QuestionPrompt
const EXAMPLE_SKIP_ENTRY = F.f02.lastSnapshot.timeline.find((e) => e.kind === 'example') as ExampleEntry
const EXAMPLE_SUBMIT_ENTRY = F.f08.lastSnapshot.timeline.find((e) => e.kind === 'example') as ExampleEntry
const PRACTICE_PROMPT_1 = promptFromTurn(F.f05.turns[2]) as QuestionPrompt
const HINT_PROMPT_1 = promptFromTurn(F.f05.turns[3]) as QuestionPrompt
const FOLLOWUP_1 = streamInfoFromTurn(F.f04.turns[3])!
const PRACTICE_ENTRY_TEMPLATE = F.f03.lastSnapshot.timeline.find((e) => e.kind === 'practice') as PracticeEntry
const TURN_FAILED_ERROR = errorFromTurn(F.f06.turns[3])!
const REVIEW_PROMPT_1_FX = promptFromTurn(F.f10.turns[0] ?? F.f07.turns[0]) as QuestionPrompt
const REVIEW_FEEDBACK_1 = promptFromTurn(F.f10.turns[1]) as FeedbackPrompt
const REVIEW_FOLLOWUP = streamInfoFromTurn(F.f10.turns[2])!
const REVIEW_PROMPT_2_FX = promptFromTurn(F.f10.turns[3]) as QuestionPrompt
const REVIEW_FEEDBACK_2 = promptFromTurn(F.f10.turns[4]) as FeedbackPrompt
const REVIEW_EXPLAIN = streamInfoFromTurn(F.f10.turns[5])!
const REVIEW_CONTINUE_PROMPT = promptFromTurn(F.f10.turns[5]) as ContinuePrompt
const COMPLETE_SNAPSHOT = F.f09.lastSnapshot
const BASE_CHAPTER = F.f01.lastSnapshot.chapter
const BASE_KPS = F.f01.lastSnapshot.progress.kps

const HINT_TEXTS = [
  HINT_PROMPT_1.hint?.text ??
    '题目要求三个量：Resistance、Power、Energy。先把时间 4.0 minutes 换成秒，再想哪些公式能把电压 V、电流 I 和电阻 R 联系起来。',
  '先用 R = V / I 求电阻；再用 P = VI 求功率；最后用 W = Pt 求能量，t 用秒。',
  '把已知量代入公式，逐项计算并写上单位：R = V / I，P = VI，W = Pt（t 用秒）。',
]

const REPHRASE_REQUEST_TEXT = '请换一种讲法，用简单的话把这一段完整讲清楚，直接说明原因和结论，不要反问或留题。'
const CHECK_STEP_GENERIC_TEXT = '请提示我这道题第一步从哪里开始，先不要给完整答案。'
const CHECK_STEP_DRAFT_TEMPLATE =
  '我想检查这一步做得对不对：{draft}。请只检查当前这一步，指出问题并给一点提示，先不要给完整答案。'

const MOCK_ME: MeResponse = { student_id: 'demo-student', display_name: 'Demo Student' }
const STORAGE_KEY = 'ait:mock:v1'
const LESSON_KEY_PREFIX = 'ait:lesson:'

type Scenario = 'summary' | 'full' | 'review' | 'complete' | 'error' | 'expired' | 'review-expired' | 'unsupported'

type IdemStatus = 'running' | 'completed' | 'failed'

interface IdemRecord {
  status: IdemStatus
  turnId: string
  version: number
}

interface MockLesson {
  regradeResult?: { verdict: Verdict; feedback: string; review: boolean }
  scenario: Scenario
  lessonNumber: number
  finalChapterComplete: boolean
  lessonId: string
  seq: number
  turnCounter: number
  tlCounter: number
  snapshot: Snapshot
  startedAt: number
  endsAt: number
  reviewDeadline: number | null
  hints: Array<{ level: number; text: string }>
  attempts: Record<string, number>
  errorTriggered: boolean
  idempotency: Record<string, IdemRecord>
  running: { actionId: string; turnId: string } | null
  reviewEnded: boolean
}

interface MockData {
  loggedIn: boolean
  lesson: MockLesson | null
}

function parseScenario(value: string | null): Scenario {
  switch (value) {
    case 'summary':
    case 'review':
    case 'complete':
    case 'error':
    case 'expired':
    case 'review-expired':
    case 'unsupported':
      return value
    default:
      return 'full'
  }
}

function freshData(): MockData {
  return { loggedIn: false, lesson: null }
}

function searchParams(): URLSearchParams {
  return typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : new URLSearchParams()
}

function loadMockData(): MockData {
  const params = searchParams()
  if (params.get('reset') === '1') {
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      // ignore
    }
    return freshData()
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return freshData()
    const parsed = JSON.parse(raw) as Partial<MockData>
    if (!parsed || typeof parsed !== 'object') return freshData()
    return {
      loggedIn: Boolean(parsed.loggedIn),
      lesson: parsed.lesson ?? null,
    }
  } catch {
    return freshData()
  }
}

let mockData: MockData = loadMockData()

function syncFromStorage(): void {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return
    const parsed = JSON.parse(raw) as Partial<MockData>
    if (!parsed || typeof parsed !== 'object') return
    if (typeof parsed.loggedIn === 'boolean') mockData.loggedIn = parsed.loggedIn
    if (parsed.lesson && typeof parsed.lesson === 'object') {
      mockData.lesson = parsed.lesson as MockLesson
    } else {
      mockData.lesson = null
    }
  } catch {
    // ignore corrupt storage
  }
}

function persist(): void {
  try {
    const toSave: MockData = { ...mockData, lesson: mockData.lesson ? clone(mockData.lesson) : null }
    // Never persist an in-flight marker across a reload; turn completes in memory.
    if (toSave.lesson) toSave.lesson.running = null
    localStorage.setItem(STORAGE_KEY, JSON.stringify(toSave))
  } catch {
    // Storage may be unavailable (private mode); mock still works in memory.
  }
}

function unauthorized(): HttpApiError {
  return new HttpApiError({ code: 'unauthorized', message: '请先登录。', retryable: false, status: 401 })
}

function lessonNotFound(): HttpApiError {
  return new HttpApiError({
    code: 'lesson_not_found',
    message: '未找到该课次，请返回开课页重新开始。',
    retryable: false,
    status: 404,
  })
}

function kpTitle(id: string | null | undefined): string {
  if (!id) return ''
  const kp = BASE_KPS.find((k) => k.id === id)
  return kp ? kp.title : id
}

function isReviewPrompt(prompt: Prompt | null | undefined): boolean {
  if (!prompt) return false
  if (prompt.kind === 'question') return prompt.stage === 'review'
  if (prompt.kind === 'feedback') return prompt.stage === 'review'
  return false
}

function deadlinesFor(lesson: MockLesson, prompt: Prompt | null): Deadline[] {
  const deadlines: Deadline[] = [{ kind: 'lesson', at_ms: lesson.endsAt }]
  if (isReviewPrompt(prompt) && lesson.reviewDeadline != null) {
    deadlines.push({ kind: 'review', at_ms: lesson.reviewDeadline })
  }
  return deadlines
}

function finalizePrompt(prompt: Prompt, lesson: MockLesson): Prompt {
  const out = clone(prompt)
  if (
    out.kind === 'question' &&
    out.stage === 'review' &&
    lesson.reviewDeadline != null
  ) {
    out.deadline = { kind: 'review', at_ms: lesson.reviewDeadline }
  }
  return out
}

function allocateTl(lesson: MockLesson): string {
  lesson.tlCounter += 1
  return `tl_${lesson.tlCounter}`
}

function makeExplainEntry(header: StreamHeader, id: string, atMs: number, text: string): ExplainEntry {
  return {
    id,
    at_ms: atMs,
    kind: 'explain',
    kp_id: header.kp_id ?? 'kp_1',
    kp_title: header.kp_title ?? kpTitle(header.kp_id),
    segment_id: header.segment?.id ?? '',
    segment_index: header.segment?.index ?? 1,
    segment_total: header.segment?.total ?? 1,
    title: header.segment?.title,
    goal: header.segment?.goal,
    text,
    visuals: clone(header.visuals ?? []),
    equations: clone(header.equations ?? []),
  }
}

function makeFollowupEntry(
  id: string,
  atMs: number,
  question: string,
  answer: string,
  stage: FollowupEntry['stage'],
  kpId: string,
): FollowupEntry {
  return { id, at_ms: atMs, kind: 'followup', question, answer, stage, kp_id: kpId }
}

function makeExampleEntry(template: ExampleEntry, id: string, atMs: number, overrides: Partial<ExampleEntry>): ExampleEntry {
  return {
    ...clone(template),
    id,
    at_ms: atMs,
    ...overrides,
  }
}

function makeReviewPrompt(lesson: MockLesson, index: 1 | 2): QuestionPrompt {
  const base = index === 1 ? REVIEW_PROMPT_1_FX : REVIEW_PROMPT_2_FX
  const prompt = clone(base)
  if (lesson.reviewDeadline != null) prompt.deadline = { kind: 'review', at_ms: lesson.reviewDeadline }
  return prompt
}

function updateKpProgress(
  lesson: MockLesson,
  verdict: Verdict,
  attempt: number,
): Snapshot['progress'] {
  const progress = clone(lesson.snapshot.progress)
  if (attempt !== 1) return progress
  if (verdict !== 'correct' && verdict !== 'partial' && verdict !== 'incorrect') return progress
  const kp = progress.kps.find((k) => k.id === 'kp_1')
  if (!kp) return progress
  kp.evidence_n += 1
  if (verdict === 'correct') {
    kp.mastery = 1
    kp.status = kp.mastery >= kp.threshold ? 'passed' : 'current'
  } else if (verdict === 'partial') {
    kp.mastery = 0.3333
    kp.status = 'current'
  } else {
    kp.mastery = 0
    kp.status = 'current'
  }
  return progress
}

function allKps(kps: KpProgressView[]): KpProgressView[] {
  return kps.map((kp) => ({
    ...clone(kp),
    status: 'passed',
    mastery: 1,
    evidence_n: kp.assessment_mode === 'explanation_only' ? 0 : Math.max(1, kp.evidence_n),
    correct_by_support: kp.assessment_mode === 'explanation_only' ? {} : { independent: 1 },
  }))
}

// ---------------------------------------------------------------------------
// Lesson creation / snapshot construction
// ---------------------------------------------------------------------------

function makeLessonSnapshot(
  lessonId: string,
  now: number,
  startedAt: number,
  endsAt: number,
): Snapshot {
  return {
    lesson_id: lessonId,
    status: 'active',
    version: 1,
    server_time_ms: now,
    chapter: clone(BASE_CHAPTER),
    lesson: { started_at_ms: startedAt, ends_at_ms: endsAt, status: 'active' },
    progress: {
      kps: clone(BASE_KPS),
      current_kp_id: 'kp_1',
      chapter_complete: false,
    },
    prompt: null,
    timeline: [],
    deadlines: [{ kind: 'lesson', at_ms: endsAt }],
    in_progress_turn_id: null,
  }
}

function scenarioForNewLesson(previous: MockLesson | null, queryScenario: Scenario): {
  scenario: Scenario
  finalChapterComplete: boolean
} {
  if (!previous) {
    return { scenario: queryScenario, finalChapterComplete: false }
  }
  if (previous.snapshot.prompt?.kind === 'summary' && previous.snapshot.prompt.next?.kind === 'remedial') {
    return { scenario: 'full', finalChapterComplete: false }
  }
  if (previous.scenario === 'full' || previous.scenario === 'error') {
    return { scenario: 'review', finalChapterComplete: true }
  }
  return { scenario: 'full', finalChapterComplete: false }
}

function createLesson(previous: MockLesson | null): MockLesson {
  const queryScenario = parseScenario(searchParams().get('scenario'))
  const { scenario, finalChapterComplete } = scenarioForNewLesson(previous, queryScenario)
  const lessonNumber = previous ? previous.lessonNumber + 1 : 1
  const now = Date.now()
  const endsAt = scenario === 'expired' ? now - 60_000 : now + 40 * 60 * 1000
  const startedAt = scenario === 'expired' ? endsAt - 40 * 60 * 1000 : now
  const reviewDeadline = scenario === 'review-expired' ? now - 5_000 : now + 5 * 60 * 1000
  const lessonId = `les_mock_${lessonNumber}_${Math.random().toString(36).slice(2, 8)}`

  const lesson: MockLesson = {
    scenario,
    lessonNumber,
    finalChapterComplete,
    lessonId,
    seq: 0,
    turnCounter: 0,
    tlCounter: 0,
    snapshot: makeLessonSnapshot(lessonId, now, startedAt, endsAt),
    startedAt,
    endsAt,
    reviewDeadline,
    hints: [],
    attempts: {},
    errorTriggered: false,
    idempotency: {},
    running: null,
    reviewEnded: false,
  }

  if (scenario === 'expired') {
    lesson.tlCounter = 3
    lesson.snapshot.version = 4
    lesson.snapshot.lesson = { started_at_ms: startedAt, ends_at_ms: endsAt, status: 'active' }
    lesson.snapshot.timeline = [
      makeExplainEntry(EXPLAIN_1.header, 'tl_1', now - 3_000, EXPLAIN_1.text),
      makeExplainEntry(EXPLAIN_2.header, 'tl_2', now - 2_500, EXPLAIN_2.text),
      makeExampleEntry(EXAMPLE_SKIP_ENTRY, 'tl_3', now - 2_000, { skipped: true, submitted: null, self_check: null }),
    ]
    lesson.snapshot.prompt = clone(PRACTICE_PROMPT_1)
    lesson.snapshot.deadlines = [{ kind: 'lesson', at_ms: endsAt }]
  } else if (scenario === 'review-expired') {
    lesson.snapshot.version = 2
    lesson.snapshot.prompt = makeReviewPrompt(lesson, 1)
    lesson.snapshot.deadlines = deadlinesFor(lesson, lesson.snapshot.prompt)
  } else if (scenario === 'unsupported') {
    lesson.tlCounter = 1
    lesson.snapshot.version = 2
    lesson.snapshot.timeline = [makeExplainEntry(EXPLAIN_1.header, 'tl_1', now - 1_000, EXPLAIN_1.text)]
    const prompt = clone(PRACTICE_PROMPT_1)
    prompt.prompt_id = 'pr_p_choice'
    prompt.input = {
      kind: 'choice',
      options: [
        { id: 'a', label: 'R = V / I' },
        { id: 'b', label: 'R = V I' },
      ],
    }
    prompt.hint = null
    prompt.hints = []
    prompt.actions = [
      { id: 'submit', label: '提交答案', variant: 'primary' },
      { id: 'check_step', label: '检查一步', variant: 'secondary' },
      { id: 'question', label: '问老师', variant: 'ghost' },
    ]
    lesson.snapshot.prompt = prompt
  }

  return lesson
}

function currentSnapshot(lesson: MockLesson): Snapshot {
  const snapshot = clone(lesson.snapshot)
  snapshot.server_time_ms = Date.now()
  snapshot.in_progress_turn_id = lesson.running ? lesson.running.turnId : null
  if (lesson.running) snapshot.server_time_ms = Date.now()
  return snapshot
}

// ---------------------------------------------------------------------------
// Turn planning
// ---------------------------------------------------------------------------

interface PlannedStream {
  header: StreamHeader
  text: string
  entry: TimelineEntry
}

interface SuccessPlan {
  kind: 'success'
  streams: PlannedStream[]
  prompt: Prompt
  timelineAdd: TimelineEntry[]
  versionBump: boolean
  progress?: Snapshot['progress']
  status?: LessonStatus
  lessonStatus?: LessonStatus
  endedReason?: LessonEndReason
}

interface ErrorPlan {
  kind: 'error'
  streams: []
  prompt: null
  timelineAdd: []
  versionBump: false
  error: ApiError
}

type TurnPlan = SuccessPlan | ErrorPlan

function actionNotAllowed(detail?: string): HttpApiError {
  return new HttpApiError({
    code: 'action_not_allowed',
    message: detail ?? '当前阶段不能执行这个动作。',
    retryable: false,
    status: 400,
  })
}

function invalidInput(message: string, field?: string): HttpApiError {
  return new HttpApiError({
    code: 'invalid_input',
    message,
    retryable: false,
    status: 400,
    details: field ? { field } : undefined,
  })
}

function numericValue(value: string, field: string): number {
  const input = value.trim().replace(/([0-9)])\s*[xXｘＸ]\s*(?=[0-9.(])/g, '$1*').replaceAll('×', '*').replaceAll('÷', '/').replaceAll('−', '-')
  const unit = input.match(/(?:Ω|W|kJ|J)$/)?.[0]
  const expected = field === 'R' ? 'Ω' : field === 'P' ? 'W' : 'J'
  if (unit && unit !== expected && !(field === 'W' && unit === 'kJ')) {
    throw invalidInput(`${field} 的单位不匹配。`, field)
  }
  const expr = unit ? input.slice(0, -unit.length).trimEnd() : input
  const token = /\s*([+*/-]?)\s*((?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)/iy
  let sum = 0
  let term = 0
  while (token.lastIndex < expr.length) {
    const first = token.lastIndex === 0
    const match = token.exec(expr)
    if (!match || (first ? ['*', '/'].includes(match[1]) : !match[1])) {
      throw invalidInput(`请检查 ${field} 的算式。`, field)
    }
    const [, op, raw] = match
    const n = Number(raw)
    if (op === '*') term *= n
    else if (op === '/') term /= n
    else {
      sum += term
      term = op === '-' ? -n : n
    }
    if (!Number.isFinite(n) || !Number.isFinite(term)) throw invalidInput('算式无效。', field)
  }
  const result = (sum + term) * (unit === 'kJ' ? 1000 : 1)
  if (!expr || !Number.isFinite(result)) throw invalidInput(`请输入有效的 ${field} 数值。`, field)
  return result
}

function approxEqual(n: number, expected: number): boolean {
  return Math.abs(n - expected) <= Math.max(0.01, Math.abs(expected) * 1e-3)
}

function hintText(level: number): string {
  const idx = Math.min(Math.max(0, level - 1), HINT_TEXTS.length - 1)
  return HINT_TEXTS[idx]
}

function followupStageFor(prompt: Prompt): FollowupEntry['stage'] {
  if (prompt.kind === 'question') return prompt.stage
  if (prompt.kind === 'feedback') return 'feedback'
  return 'explain'
}

function followupSourceFor(prompt: Prompt): { header: StreamHeader; text: string } {
  if (
    (prompt.kind === 'question' && prompt.stage === 'review') ||
    (prompt.kind === 'feedback' && prompt.stage === 'review')
  ) {
    return REVIEW_FOLLOWUP
  }
  return FOLLOWUP_1
}

function addStream(
  lesson: MockLesson,
  source: { header: StreamHeader; text: string },
  atMs: number,
  entryId?: string,
): PlannedStream {
  const id = entryId ?? allocateTl(lesson)
  const header = clone(source.header)
  header.stream_id = ''
  header.entry_id = id
  const entry = makeExplainEntry(header, id, atMs, source.text)
  return { header, text: source.text, entry }
}

function addFollowupStream(
  lesson: MockLesson,
  prompt: Prompt,
  question: string,
  atMs: number,
  answerOverride?: string,
): PlannedStream {
  const source = followupSourceFor(prompt)
  const stage = followupStageFor(prompt)
  const id = allocateTl(lesson)
  const header = clone(source.header)
  header.stream_id = ''
  header.entry_id = id
  header.kind = 'followup'
  header.question = question
  header.stage = stage
  header.kp_id = prompt.kind === 'question' || prompt.kind === 'continue' ? (prompt.kp_id ?? 'kp_1') : 'kp_1'
  delete header.kp_title
  delete header.segment
  delete header.visuals
  delete header.equations
  const answer = answerOverride ?? source.text
  const entry = makeFollowupEntry(id, atMs, question, answer, stage, header.kp_id ?? 'kp_1')
  return { header, text: answer, entry }
}

function summarize(
  lesson: MockLesson,
  text: string,
  chapterComplete: boolean,
  covered: string[],
  kps = lesson.snapshot.progress.kps,
): { prompt: SummaryPrompt; entry: SummaryEntry } {
  const id = allocateTl(lesson)
  const now = Date.now()
  const assessable = kps.filter(kp => kp.assessment_mode !== 'explanation_only')
  const local = assessable.filter(kp => covered.includes(kp.id))
  const weak = local.filter(kp => kp.status !== 'passed' && kp.evidence_n > 0).map(kp => kp.id)
  const summary = {
    text,
    chapter_complete: chapterComplete,
    covered_kp_ids: covered,
    lesson_evidence: Object.fromEntries(local.map(kp => [kp.id, kp.correct_by_support ?? {}])),
    unavailable_kp_ids: [],
    weak_kp_ids: weak,
    explained_kp_ids: kps.filter(kp => kp.assessment_mode === 'explanation_only' && covered.includes(kp.id)).map(kp => kp.id),
    mastered_kp_ids: local.filter(kp => kp.status === 'passed').map(kp => kp.id),
    unverified_kp_ids: local.filter(kp => kp.status !== 'passed' && !kp.evidence_n).map(kp => kp.id),
    chapter_progress: { mastered: assessable.filter(kp => kp.status === 'passed').length, total: assessable.length },
  }
  const next = chapterComplete
    ? { kind: 'chapter_complete' as const, label: '本章已完成' }
    : weak.length && searchParams().get('scenario') === 'remedial'
      ? { kind: 'remedial' as const, label: '开始补救', credit_cost: 1, targets: weak.map(id => kpTitle(id)) }
      : { kind: 'next_lesson' as const, label: '开始下一节', credit_cost: 1 }
  const prompt: SummaryPrompt = {
    kind: 'summary',
    prompt_id: `pr_sum_${lesson.turnCounter + 1}`,
    lesson_status: 'ended',
    ...summary,
    next,
    actions: [],
  }
  return { prompt, entry: { id, at_ms: now, kind: 'summary', ...summary } }
}

function buildCompleteSummaryPlan(lesson: MockLesson): SuccessPlan {
  const kps = lesson.finalChapterComplete ? allKps(lesson.snapshot.progress.kps) : lesson.snapshot.progress.kps
  const covered = ['kp_1']
  const text = lesson.finalChapterComplete
    ? `本章 ${kps.length} 个教学知识点已全部完成。`
    : '本节学习已结束。'
  const { prompt, entry } = summarize(lesson, text, lesson.finalChapterComplete, covered, kps)
  return {
    kind: 'success',
    streams: [],
    prompt,
    timelineAdd: [entry],
    versionBump: true,
    progress: { ...clone(lesson.snapshot.progress), kps, chapter_complete: lesson.finalChapterComplete, current_kp_id: lesson.finalChapterComplete ? null : lesson.snapshot.progress.current_kp_id },
    status: 'ended',
    lessonStatus: 'ended',
    endedReason: 'completed',
  }
}

function timeoutSummaryPlan(lesson: MockLesson): SuccessPlan {
  const covered = ['kp_1']
  const text = '本节时间已到，已为你生成本节总结。'
  const { prompt, entry } = summarize(lesson, text, false, covered)
  return {
    kind: 'success',
    streams: [],
    prompt,
    timelineAdd: [entry],
    versionBump: true,
    status: 'ended',
    lessonStatus: 'ended',
    endedReason: 'timeout',
  }
}

function startExplainPlan(lesson: MockLesson): SuccessPlan {
  const now = Date.now()
  const streams = [addStream(lesson, EXPLAIN_1, now)]
  const prompt = clone(CONTINUE_1)
  return {
    kind: 'success',
    streams,
    prompt,
    timelineAdd: streams.map((s) => s.entry),
    versionBump: true,
  }
}

function mixedSummaryPlan(lesson: MockLesson): SuccessPlan {
  const progress = clone(lesson.snapshot.progress)
  progress.kps = [...allKps(progress.kps.slice(0, 3)), ...progress.kps.slice(3)]
  progress.current_kp_id = 'kp_4'
  const current = progress.kps.find(kp => kp.id === 'kp_4')
  if (current) {
    current.status = 'current'
    current.evidence_n = 4
    current.correct_by_support = { hint: 1, question: 1, repeat: 2, unknown: 1 }
  }
  const { prompt, entry } = summarize(
    lesson, '本节学习已结束。', false, ['kp_3', 'kp_4', 'kp_5'], progress.kps,
  )
  return {
    kind: 'success', streams: [], prompt, timelineAdd: [entry], versionBump: true,
    progress, status: 'ended', lessonStatus: 'ended', endedReason: 'completed',
  }
}

function completeStartPlan(lesson: MockLesson): SuccessPlan {
  const { kps } = COMPLETE_SNAPSHOT.progress
  const { prompt, entry: summaryEntry } = summarize(
    lesson, (COMPLETE_SNAPSHOT.prompt as SummaryPrompt).text, true, ['kp_9'], kps,
  )
  return {
    kind: 'success',
    streams: [],
    prompt,
    timelineAdd: [summaryEntry],
    versionBump: true,
    progress: clone(COMPLETE_SNAPSHOT.progress),
    status: 'ended',
    lessonStatus: 'ended',
    endedReason: 'completed',
  }
}

function reviewStartPlan(lesson: MockLesson): SuccessPlan {
  const prompt = makeReviewPrompt(lesson, 1)
  return {
    kind: 'success',
    streams: [],
    prompt,
    timelineAdd: [],
    versionBump: true,
  }
}

function continueExplain2Plan(lesson: MockLesson): SuccessPlan {
  const now = Date.now()
  const streams = [addStream(lesson, EXPLAIN_2, now)]
  const prompt = clone(EXAMPLE_PROMPT)
  return {
    kind: 'success',
    streams,
    prompt,
    timelineAdd: streams.map((s) => s.entry),
    versionBump: true,
  }
}

function exampleToPracticePlan(
  lesson: MockLesson,
  prompt: QuestionPrompt,
  action: Extract<StudentAction, { type: 'submit' | 'skip' }>,
): SuccessPlan {
  const now = Date.now()
  const entryId = allocateTl(lesson)
  let entry: ExampleEntry
  if (action.type === 'skip') {
    entry = makeExampleEntry(EXAMPLE_SKIP_ENTRY, entryId, now, {
      skipped: true,
      submitted: null,
      self_check: null,
    })
  } else {
    const submitted = clone(action.input)
    const text = submitted.kind === 'short_text' ? submitted.text.trim() : ''
    const correct = text.length > 0
    entry = makeExampleEntry(EXAMPLE_SUBMIT_ENTRY, entryId, now, {
      submitted,
      skipped: false,
      self_check: {
        verdict: correct ? 'correct' : 'incorrect',
        detail: correct ? '数值与单位都正确。' : '还没有填写完整的答案，请对照解答检查。',
        score: correct ? 1 : 0,
      },
    })
  }
  const practice = clone(PRACTICE_PROMPT_1)
  practice.prompt_id = 'pr_p_1'
  practice.attempt = { current: 1, max: 2 }
  practice.hint = null
  practice.hints = []
  practice.actions = [
    { id: 'submit', label: '提交答案', variant: 'primary' },
    { id: 'hint', label: '给点提示', variant: 'secondary' },
    { id: 'check_step', label: '检查一步', variant: 'secondary' },
    { id: 'question', label: '问老师', variant: 'ghost' },
  ]
  lesson.hints = []
  lesson.attempts[prompt.question_id] = 1
  return {
    kind: 'success',
    streams: [],
    prompt: practice,
    timelineAdd: [entry],
    versionBump: true,
  }
}

function hintPlan(lesson: MockLesson, prompt: QuestionPrompt): SuccessPlan {
  const level = lesson.hints.length + 1
  const hint = { level, text: hintText(level) }
  lesson.hints.push(hint)
  const next = clone(prompt)
  next.prompt_id = `pr_p_h${level}_${lesson.turnCounter + 1}`
  next.hint = clone(hint)
  next.hints = clone(lesson.hints)
  next.attempt = next.attempt ?? { current: lesson.attempts[prompt.question_id] ?? 1, max: 2 }
  next.actions = next.actions.map((a) =>
    a.id === 'hint' ? { ...a, label: '再给一点提示' } : a,
  )
  return {
    kind: 'success',
    streams: [],
    prompt: next,
    timelineAdd: [],
    versionBump: true,
  }
}

function practiceGuidance(
  verdict: Verdict,
  support: string,
  mastery: { level: number; threshold: number } | undefined,
  hasCorrectRecord: boolean,
  actionIds: string[],
): { known: string[]; next_step: string } {
  const known: string[] = []
  let nextStep: string
  if (verdict === 'correct') {
    known.push(
      {
        independent: '这道题你独立答对了。',
        hint: '你在提示的帮助下答对了，说明方法已经会了。',
        question: '你提问后自己答对了。',
        repeat: '这次重做你答对了。',
        unknown: '这道题你答对了，做得不错。',
      }[support] ?? '这道题你答对了，做得不错。'
    )
    if (mastery && mastery.threshold > 0 && mastery.level >= mastery.threshold) {
      known.push('这个知识点已经达到通过标准。')
    }
    nextStep = actionIds.includes('continue')
      ? '点「继续」进入下一步。'
      : '看看上面的反馈，再选择下一步操作。'
  } else if (verdict === 'incorrect' || verdict === 'partial') {
    known.push('这次作答已经保存，不会扣掉你之前的正确记录。')
    if (hasCorrectRecord) known.push('这个知识点你已经有过答对记录。')
    nextStep = actionIds.includes('retry')
      ? '先看上面的反馈，改好后点「再试一次」；也可以点「检查一步」或「问老师」。'
      : '先看反馈确认哪一步出错，再点「继续」；也可以「问老师」。'
  } else {
    known.push('这次作答已经保存，不计分也不算答错。')
    nextStep = '点「重判原答」使用已保存的答案，无需重新作答。'
  }
  return { known, next_step: nextStep }
}

function practiceFeedbackPlan(
  lesson: MockLesson,
  prompt: QuestionPrompt,
  action: Extract<StudentAction, { type: 'submit' }>,
): SuccessPlan | ErrorPlan {
  if (lesson.scenario === 'error' && !lesson.errorTriggered) {
    lesson.errorTriggered = true
    return {
      kind: 'error',
      streams: [],
      prompt: null,
      timelineAdd: [],
      versionBump: false,
      error: clone(TURN_FAILED_ERROR),
    }
  }
  const now = Date.now()
  const qid = prompt.question_id
  const attempt = lesson.attempts[qid] ?? prompt.attempt?.current ?? 1
  lesson.attempts[qid] = attempt
  const input = action.input
  if (input.kind !== 'numeric') {
    throw invalidInput('输入类型不匹配。')
  }
  const values = input.values
  const checks = [
    approxEqual(numericValue(values.R ?? '', 'R'), 4),
    approxEqual(numericValue(values.P ?? '', 'P'), 36),
    approxEqual(numericValue(values.W ?? '', 'W'), 8640),
  ]
  const allCorrect = checks.every(Boolean)
  const anyCorrect = checks.some(Boolean)
  let verdict: Verdict
  let detail: string | undefined
  let feedback: string
  if (allCorrect) {
    verdict = 'correct'
    detail = undefined
    feedback = '电阻、功率和能量都算对了：R = V / I = 4.0 Ω，P = VI = 36 W，W = Pt = 8640 J。'
  } else if (anyCorrect) {
    verdict = 'partial'
    detail = PRACTICE_ENTRY_TEMPLATE.detail ?? '需检查字段：R'
    feedback = PRACTICE_ENTRY_TEMPLATE.feedback
  } else {
    verdict = 'incorrect'
    detail = '需检查字段：R、P、W'
    feedback = '三个量都需要再检查：先求 R = V / I，再求 P = VI，最后求 W = Pt（t 用秒）。'
  }
  const recovery = searchParams().get('regrade')
  if (attempt === 1 && (recovery === 'success' || recovery === 'review')) {
    lesson.regradeResult = { verdict, feedback, review: recovery === 'review' }
    verdict = 'needs_judge'
    feedback = '暂时无法判分。原答已保存，无需重新作答。'
    detail = undefined
  }
  const progress = updateKpProgress(lesson, verdict, attempt)
  const kp = progress.kps.find((k) => k.id === 'kp_1')
  const hints = clone(lesson.hints)
  const entryId = allocateTl(lesson)
  const entry: PracticeEntry = {
    id: entryId,
    at_ms: now,
    kind: 'practice',
    question_id: qid,
    stem: prompt.stem,
    input: clone(prompt.input),
    submitted: clone(input),
    verdict,
    ...(detail ? { detail } : {}),
    feedback,
    hint_level: hints.length,
    hints,
    attempt: { current: attempt, max: 2 },
  }
  const actions: FeedbackPrompt['actions'] = attempt < 2
    ? [
        { id: 'continue', label: '继续', variant: 'primary' },
        { id: 'retry', label: '再试一次', variant: 'secondary' },
        { id: 'question', label: '问老师', variant: 'ghost' },
      ]
    : [
        { id: 'continue', label: '继续', variant: 'primary' },
        { id: 'question', label: '问老师', variant: 'ghost' },
      ]
  const support = attempt > 1 ? 'repeat' : hints.length > 0 ? 'hint' : 'independent'
  const mastery = {
    level: kp ? kp.mastery : 0,
    threshold: kp ? kp.threshold : 0.75,
    evidence_n: kp ? kp.evidence_n : 0,
    status: kp?.status,
  }
  const hasCorrectRecord = Object.values(kp?.correct_by_support ?? {}).some((count) => (count ?? 0) > 0)
  const guidance = practiceGuidance(
    verdict,
    support,
    mastery,
    hasCorrectRecord,
    actions.map((a) => a.id),
  )
  const feedbackPrompt: FeedbackPrompt = {
    kind: 'feedback',
    prompt_id: `pr_fb_${lesson.turnCounter + 1}`,
    stage: 'practice',
    question_id: qid,
    verdict,
    ...(detail ? { detail } : {}),
    feedback,
    support,
    mastery,
    known: guidance.known,
    next_step: guidance.next_step,
    actions,
  }
  return {
    kind: 'success',
    streams: [],
    prompt: feedbackPrompt,
    timelineAdd: [entry],
    versionBump: true,
    progress,
  }
}

function retryPlan(lesson: MockLesson, prompt: FeedbackPrompt): SuccessPlan {
  const qid = prompt.question_id
  const current = lesson.attempts[qid] ?? 1
  const nextAttempt = current + 1
  if (nextAttempt > 2) throw actionNotAllowed('已达到最大作答次数。')
  lesson.attempts[qid] = nextAttempt
  lesson.hints = []
  const next = clone(PRACTICE_PROMPT_1)
  next.prompt_id = `pr_p_retry_${nextAttempt}`
  next.attempt = { current: nextAttempt, max: 2 }
  next.hint = null
  next.hints = []
  next.actions = [
    { id: 'submit', label: '提交答案', variant: 'primary' },
    { id: 'hint', label: '给点提示', variant: 'secondary' },
    { id: 'check_step', label: '检查一步', variant: 'secondary' },
    { id: 'question', label: '问老师', variant: 'ghost' },
  ]
  return {
    kind: 'success',
    streams: [],
    prompt: next,
    timelineAdd: [],
    versionBump: true,
  }
}

function practiceSummaryPlan(lesson: MockLesson): SuccessPlan {
  const { prompt, entry } = summarize(lesson, '本节练习已结束。', false, ['kp_1'])
  return {
    kind: 'success',
    streams: [],
    prompt,
    timelineAdd: [entry],
    versionBump: true,
    status: 'ended',
    lessonStatus: 'ended',
    endedReason: 'completed',
  }
}

function followupPlan(
  lesson: MockLesson,
  prompt: Prompt,
  question: string,
  answerOverride?: string,
): SuccessPlan {
  const now = Date.now()
  const stream = addFollowupStream(lesson, prompt, question, now, answerOverride)
  const next = clone(prompt) as Prompt
  next.prompt_id = `${prompt.prompt_id}_q${lesson.turnCounter + 1}`
  return {
    kind: 'success',
    streams: [stream],
    prompt: next,
    timelineAdd: [stream.entry],
    versionBump: true,
  }
}

function questionPlan(
  lesson: MockLesson,
  prompt: Prompt,
  action: Extract<StudentAction, { type: 'question' }>,
): SuccessPlan {
  return followupPlan(lesson, prompt, action.text.trim())
}

function reviewFeedbackPlan(
  lesson: MockLesson,
  prompt: QuestionPrompt,
  action: Extract<StudentAction, { type: 'submit' }>,
): SuccessPlan {
  const now = Date.now()
  const qid = prompt.question_id
  const progress = prompt.progress ?? { index: 1, total: 2 }
  const input = action.input
  const answerText = input.kind === 'short_text' ? input.text : ''
  const isOhmQuestion = qid === REVIEW_PROMPT_2_FX.question_id
  let verdict: Verdict
  let detail: string
  let feedback: string
  if (isOhmQuestion) {
    const good = /v\s*=\s*i|i\s*=\s*v\s*\/\s*r|ohm/i.test(answerText)
    verdict = good ? 'correct' : 'incorrect'
    detail = good
      ? (REVIEW_FEEDBACK_2.detail ?? '公式与变量含义都正确。')
      : "缺少关键公式：Ohm's law 写作 V = IR。"
    feedback = good
      ? REVIEW_FEEDBACK_2.feedback
      : "再想想 Ohm's law 的公式：电压 V、电流 I 与电阻 R 满足 V = IR。"
  } else {
    const good = /oppos|阻碍|ratio|v\s*\/\s*i/i.test(answerText)
    verdict = good ? 'correct' : 'incorrect'
    detail = good
      ? '定义与单位都正确。'
      : (REVIEW_FEEDBACK_1.detail ?? '缺少关键点：电阻是导体对电流的阻碍作用。')
    feedback = good
      ? '正确：电阻表示导体对电流的阻碍作用，定义式 R = V / I。'
      : REVIEW_FEEDBACK_1.feedback
  }
  const entryId = allocateTl(lesson)
  const entry: ReviewEntry = {
    id: entryId,
    at_ms: now,
    kind: 'review',
    question_id: qid,
    stem: prompt.stem,
    input: clone(prompt.input),
    submitted: clone(input),
    verdict,
    detail,
    feedback,
    attempt: { current: 1, max: 1 },
  }
  const hasMore = progress.index < progress.total
  const feedbackPrompt: FeedbackPrompt = {
    kind: 'feedback',
    prompt_id: `pr_rfb_${progress.index}_${lesson.turnCounter + 1}`,
    stage: 'review',
    question_id: qid,
    verdict,
    detail,
    feedback,
    progress,
    known: ['这道复习题不计入本章的掌握记录。'],
    next_step: hasMore ? '点「继续下一题」。' : '点「继续」回到讲解/学习。',
    actions: [
      { id: 'continue', label: hasMore ? '继续下一题' : '继续', variant: 'primary' },
      { id: 'question', label: '问老师', variant: 'ghost' },
    ],
  }
  return {
    kind: 'success',
    streams: [],
    prompt: feedbackPrompt,
    timelineAdd: [entry],
    versionBump: true,
  }
}

function nextReviewQuestionPlan(lesson: MockLesson): SuccessPlan {
  return {
    kind: 'success',
    streams: [],
    prompt: makeReviewPrompt(lesson, 2),
    timelineAdd: [],
    versionBump: true,
  }
}

function reviewContinueRestopPlan(prompt: QuestionPrompt, lesson: MockLesson): SuccessPlan {
  const next = clone(prompt)
  next.prompt_id = `${prompt.prompt_id}_c${lesson.turnCounter + 1}`
  return {
    kind: 'success',
    streams: [],
    prompt: next,
    timelineAdd: [],
    versionBump: true,
  }
}

function reviewEndExplainPlan(lesson: MockLesson): SuccessPlan {
  const now = Date.now()
  const streams = [addStream(lesson, REVIEW_EXPLAIN, now)]
  lesson.reviewEnded = true
  const prompt = clone(REVIEW_CONTINUE_PROMPT)
  prompt.prompt_id = `pr_review_continue_${lesson.turnCounter + 1}`
  return {
    kind: 'success',
    streams,
    prompt,
    timelineAdd: streams.map((s) => s.entry),
    versionBump: true,
  }
}

function buildPlan(lesson: MockLesson, action: StudentAction): TurnPlan {
  const now = Date.now()
  const prompt = lesson.snapshot.prompt

  // Lesson timebox guard: any action after the lesson deadline settles as timeout summary.
  if (lesson.snapshot.status === 'active' && now >= lesson.endsAt) {
    return timeoutSummaryPlan(lesson)
  }

  if (action.type === 'start') {
    if (lesson.scenario === 'summary') return mixedSummaryPlan(lesson)
    if (lesson.scenario === 'complete') return completeStartPlan(lesson)
    if (lesson.scenario === 'review') return reviewStartPlan(lesson)
    return startExplainPlan(lesson)
  }

  // Review deadline guard: after the review deadline, jump to review_end -> explain (no feedback gate).
  if (
    prompt &&
    isReviewPrompt(prompt) &&
    lesson.reviewDeadline != null &&
    now >= lesson.reviewDeadline &&
    action.type !== 'question'
  ) {
    return reviewEndExplainPlan(lesson)
  }

  if (!prompt) throw actionNotAllowed()

  if (action.type === 'question') {
    return questionPlan(lesson, prompt, action)
  }

  if (action.type === 'rephrase') {
    if (prompt.kind !== 'continue' || !prompt.actions.some((a) => a.id === 'rephrase')) {
      throw actionNotAllowed()
    }
    const entry = lesson.snapshot.timeline.findLast(item => item.kind === 'explain')
    const answer = entry?.segment_index === 2
      ? '功率告诉我们每秒放出多少热量。把时间换成秒，再乘以功率，就得到总热量 W = Pt，单位是焦耳。'
      : '电流通过电阻会发热。功率 P 表示每秒转化的能量，用电压乘电流就能算出它。因为 V = IR，所以 P = VI 也可以写成 P = I²R。再乘以通电时间，就得到热量 W = Pt。'
    return followupPlan(lesson, prompt, REPHRASE_REQUEST_TEXT, answer)
  }

  if (action.type === 'check_step') {
    if (prompt.kind !== 'question' || !prompt.actions.some((a) => a.id === 'check_step')) {
      throw actionNotAllowed()
    }
    const draft = action.draft?.trim() ?? ''
    const text = draft
      ? CHECK_STEP_DRAFT_TEMPLATE.replace('{draft}', draft)
      : CHECK_STEP_GENERIC_TEXT
    return followupPlan(lesson, prompt, text)
  }

  if (prompt.kind === 'continue') {
    if (action.type !== 'continue') throw actionNotAllowed()
    if (lesson.reviewEnded) {
      return buildCompleteSummaryPlan(lesson)
    }
    if (lesson.scenario === 'review') {
      // A review-only mock lesson that somehow asks to continue without a review end.
      return reviewEndExplainPlan(lesson)
    }
    return continueExplain2Plan(lesson)
  }

  if (prompt.kind === 'question') {
    if (prompt.stage === 'example') {
      if (action.type === 'skip' || action.type === 'submit') {
        return exampleToPracticePlan(lesson, prompt, action)
      }
    } else if (prompt.stage === 'practice') {
      if (action.type === 'hint') return hintPlan(lesson, prompt)
      if (action.type === 'submit') return practiceFeedbackPlan(lesson, prompt, action)
    } else if (prompt.stage === 'review') {
      if (action.type === 'submit') return reviewFeedbackPlan(lesson, prompt, action)
      if (action.type === 'continue') return reviewContinueRestopPlan(prompt, lesson)
    }
  }

  if (prompt.kind === 'feedback' && prompt.stage === 'practice') {
    if (action.type === 'retry') return retryPlan(lesson, prompt)
    if (action.type === 'continue') return practiceSummaryPlan(lesson)
  }

  if (prompt.kind === 'feedback' && prompt.stage === 'review') {
    if (action.type === 'continue') {
      const progress = prompt.progress ?? { index: 1, total: 1 }
      if (progress.index < progress.total) return nextReviewQuestionPlan(lesson)
      return reviewEndExplainPlan(lesson)
    }
  }

  throw actionNotAllowed()
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

function isLessonExpiredNow(lesson: MockLesson): boolean {
  return lesson.snapshot.status === 'active' && Date.now() >= lesson.endsAt
}

function isReviewExpiredNow(lesson: MockLesson): boolean {
  const prompt = lesson.snapshot.prompt
  return Boolean(
    prompt &&
      isReviewPrompt(prompt) &&
      lesson.reviewDeadline != null &&
      Date.now() >= lesson.reviewDeadline,
  )
}

function validateAction(lesson: MockLesson, action: StudentAction): void {
  const snapshot = lesson.snapshot
  const prompt = snapshot.prompt
  const knownTypes: ActionType[] = [
    'start', 'submit', 'question', 'hint', 'continue', 'retry', 'skip', 'rephrase', 'check_step',
  ]
  if (!knownTypes.includes(action.type)) throw actionNotAllowed()

  if (action.type === 'start') {
    if (!(snapshot.status === 'active' && prompt === null)) throw actionNotAllowed('当前不需要重新开始。')
    return
  }

  const expiredLesson = isLessonExpiredNow(lesson)
  const expiredReview = isReviewExpiredNow(lesson)

  if (!prompt) {
    // An overdue active lesson with no prompt still settles via `continue` (timebox guard).
    if (expiredLesson && action.type === 'continue') return
    throw actionNotAllowed()
  }

  if (!expiredLesson) {
    const allowedByPrompt = prompt.actions.some((a) => a.id === action.type)
    const allowedByDeadline =
      (expiredReview && (action.type === 'submit' || action.type === 'continue')) ||
      (action.type === 'continue' &&
        (prompt.kind === 'question' ? prompt.stage === 'review' : prompt.kind === 'feedback' ? prompt.stage === 'review' : false))
    if (!allowedByPrompt && !allowedByDeadline) {
      throw actionNotAllowed()
    }
  }

  if (action.type === 'question') {
    if (typeof action.text !== 'string' || action.text.trim().length === 0) {
      throw invalidInput('问题不能为空。', 'question')
    }
    return
  }

  if (action.type === 'check_step') {
    const draft = (action as { draft?: unknown }).draft
    if (draft !== undefined && draft !== null) {
      if (typeof draft !== 'string') throw invalidInput('draft 必须是字符串。', 'draft')
      if (draft.length > 1000) throw invalidInput('draft 不能超过 1000 字。', 'draft')
    }
    return
  }

  if (action.type === 'rephrase') return

  if (action.type !== 'submit') return

  if (expiredLesson) return

  if (prompt.kind !== 'question') throw actionNotAllowed()
  const spec = prompt.input
  if (spec.kind === 'multi_part') {
    throw invalidInput('模拟模式无法判定多小问题，请使用真实课堂服务。', 'input')
  }
  if (spec.kind === 'numeric') {
    if (action.input.kind !== 'numeric') throw invalidInput('输入类型不匹配。', 'input')
    const values = action.input.values
    if (!values || typeof values !== 'object') throw invalidInput('缺少输入值。', 'input')
    if (spec.written?.length) {
      throw invalidInput('模拟模式无法判定混合题，请使用真实课堂服务。', 'input')
    }
    const expectedKeys = spec.fields.map((f) => f.key)
    const actualKeys = Object.keys(values)
    for (const key of expectedKeys) {
      if (!(key in values) || typeof values[key] !== 'string') {
        throw invalidInput(`缺少字段：${key}`, key)
      }
    }
    for (const key of actualKeys) {
      if (!expectedKeys.includes(key)) throw invalidInput(`未知字段：${key}`, key)
    }
  } else if (spec.kind === 'short_text') {
    if (action.input.kind !== 'short_text' || typeof action.input.text !== 'string') {
      throw invalidInput('输入类型不匹配。', 'text')
    }
    if (action.input.text.trim().length === 0) {
      throw invalidInput('答案不能为空。', 'text')
    }
  } else {
    throw invalidInput('暂不支持此题型。', 'input')
  }
}

// ---------------------------------------------------------------------------
// Turn application / streaming
// ---------------------------------------------------------------------------

interface AppliedTurn {
  snapshot: Snapshot
  prompt: Prompt | null
  error: ApiError | null
}

function applyPlan(lesson: MockLesson, action: StudentAction, turnId: string, plan: TurnPlan): AppliedTurn {
  if (plan.kind === 'error') {
    lesson.running = null
    lesson.idempotency[action.action_id] = {
      status: 'failed',
      turnId,
      version: lesson.snapshot.version,
    }
    persist()
    return { snapshot: currentSnapshot(lesson), prompt: null, error: clone(plan.error) }
  }
  const prev = lesson.snapshot
  const prompt = finalizePrompt(plan.prompt, lesson)
  const version = plan.versionBump ? prev.version + 1 : prev.version
  const lessonStatus = plan.lessonStatus ?? prev.lesson.status
  const lessonInfo = { ...clone(prev.lesson), status: lessonStatus }
  if (plan.endedReason) lessonInfo.ended_reason = plan.endedReason
  const snapshot: Snapshot = {
    lesson_id: lesson.lessonId,
    status: plan.status ?? prev.status,
    version,
    server_time_ms: Date.now(),
    chapter: clone(prev.chapter),
    lesson: lessonInfo,
    progress: plan.progress ? clone(plan.progress) : clone(prev.progress),
    prompt,
    timeline: [...clone(prev.timeline), ...clone(plan.timelineAdd)],
    regrades: prev.regrades,
    deadlines: deadlinesFor(lesson, prompt),
    in_progress_turn_id: null,
  }
  const pending = plan.timelineAdd.find(item => item.kind === 'practice' && item.verdict === 'needs_judge')
  if (pending?.kind === 'practice') {
    snapshot.regrades = [{
      submission_id: pending.id, question_id: pending.question_id, attempt: 1,
      verdict: pending.verdict, feedback: pending.feedback, status: 'pending',
    }]
  }
  lesson.snapshot = snapshot
  lesson.running = null
  lesson.idempotency[action.action_id] = {
    status: 'completed',
    turnId,
    version,
  }
  persist()
  return { snapshot: clone(snapshot), prompt: clone(prompt), error: null }
}

function splitText(text: string, size: number): string[] {
  const chars = Array.from(text)
  const chunks: string[] = []
  for (let i = 0; i < chars.length; i += size) {
    chunks.push(chars.slice(i, i + size).join(''))
  }
  return chunks
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError())
      return
    }
    const timer = setTimeout(() => {
      cleanup()
      resolve()
    }, ms)
    const onAbort = () => {
      cleanup()
      reject(abortError())
    }
    const cleanup = () => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', onAbort)
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

function emitTurn(
  lesson: MockLesson,
  action: StudentAction,
  turnId: string,
  plan: TurnPlan,
  handlers: TurnHandlers,
  onApplied: (result: AppliedTurn) => void,
): Promise<void> {
  const { signal } = handlers
  const nextSeq = () => {
    lesson.seq += 1
    return lesson.seq
  }
  const base = (): { turn_id: string; seq: number; at_ms: number } => ({
    turn_id: turnId,
    seq: nextSeq(),
    at_ms: Date.now(),
  })

  const run = async (): Promise<void> => {
    handlers.onEvent({
      ...base(),
      type: 'turn_started',
      action_type: action.type,
      expected_version: action.expected_version,
    })

    for (let i = 0; i < plan.streams.length; i += 1) {
      const planned = plan.streams[i]
      const streamId = `s_${turnId}_${i + 1}`
      const header: StreamHeader = {
        ...clone(planned.header),
        stream_id: streamId,
        entry_id: planned.entry.id,
      }
      handlers.onEvent({
        ...base(),
        type: 'stream_started',
        stream: header,
      })
      const chunkSize = header.kind === 'followup' ? 6 : 5
      const chunks = splitText(planned.text, chunkSize)
      for (const chunk of chunks) {
        await sleep(30, signal)
        handlers.onEvent({
          ...base(),
          type: 'stream_delta',
          stream_id: streamId,
          text: chunk,
        })
      }
      handlers.onEvent({
        ...base(),
        type: 'stream_ended',
        stream_id: streamId,
      })
    }

    if (plan.kind === 'error') {
      handlers.onEvent({
        ...base(),
        type: 'error',
        error: clone(plan.error),
      })
      const result = applyPlan(lesson, action, turnId, plan)
      onApplied(result)
      handlers.onEvent({
        ...base(),
        type: 'turn_completed',
        snapshot: clone(result.snapshot),
      })
      return
    }

    const result = applyPlan(lesson, action, turnId, plan)
    onApplied(result)
    if (result.prompt) {
      handlers.onEvent({
        ...base(),
        type: 'prompt',
        prompt: clone(result.prompt),
      })
    }
    const completed: TurnCompletedEvent = {
      ...base(),
      type: 'turn_completed',
      snapshot: clone(result.snapshot),
    }
    handlers.onEvent(completed)
  }

  return run().catch((error: unknown) => {
    if (error instanceof DOMException && error.name === 'AbortError') {
      // Server-side turn keeps running after client disconnect: commit result so GET state recovers.
      const existing = lesson.idempotency[action.action_id]
      if (!existing || existing.status === 'running') {
        const result = applyPlan(lesson, action, turnId, plan)
        onApplied(result)
      }
      throw error
    }
    throw error
  })
}

// ---------------------------------------------------------------------------
// Transport implementation
// ---------------------------------------------------------------------------

export function createMockTransport(): LessonTransport {
  return {
    mode: 'mock',

    async getMe(): Promise<MeResponse> {
      await sleep(40)
      if (!mockData.loggedIn) throw unauthorized()
      return clone(MOCK_ME)
    },

    async devLogin(): Promise<MeResponse> {
      await sleep(80)
      mockData.loggedIn = true
      persist()
      return clone(MOCK_ME)
    },

    async getChapters() {
      syncFromStorage()
      const snapshot = mockData.lesson?.snapshot
      const next = snapshot?.prompt?.kind === 'summary' ? snapshot.prompt.next : null
      const active = snapshot?.status === 'active'
      const complete = next?.kind === 'chapter_complete'
      const remedial = next?.kind === 'remedial'

      return { chapters: [{
        chapter_id: BASE_CHAPTER.id,
        title: BASE_CHAPTER.title,
        subject: BASE_CHAPTER.subject ?? 'Physics',
        status: active ? 'active' : complete ? 'completed' : remedial ? 'review' : 'available',
        next: {
          kind: active ? 'resume' : complete ? 'completed' : remedial ? 'remedial' : 'normal',
          targets: next?.targets ?? [],
          credit_cost: active || complete ? 0 : 1,
        },
      }] }
    },

    async logout(): Promise<void> {
      await sleep(30)
      mockData = freshData()
      persist()
      try {
        const keys: string[] = []
        for (let i = 0; i < localStorage.length; i += 1) {
          const k = localStorage.key(i)
          if (k && k.startsWith(LESSON_KEY_PREFIX)) keys.push(k)
        }
        keys.forEach((k) => localStorage.removeItem(k))
      } catch {
        // ignore
      }
    },

    async openLesson(request: OpenLessonRequest): Promise<OpenLessonResponse> {
      await sleep(120)
      syncFromStorage()
      if (!mockData.loggedIn) throw unauthorized()
      const errorMode = searchParams().get('mockError')
      if (errorMode === 'insufficient_credit') {
        throw new HttpApiError({
          code: 'insufficient_credit',
          message: '课时余额不足，请联系管理员充值。',
          retryable: false,
          status: 402,
        })
      }
      if (errorMode === 'chapter_complete') {
        throw new HttpApiError({
          code: 'chapter_complete',
          message: '本章已完成，无需再开新节。',
          retryable: false,
          status: 409,
        })
      }
      if (errorMode === 'chapter_not_available') {
        throw new HttpApiError({
          code: 'chapter_not_available',
          message: '当前章节暂不可开课。',
          retryable: false,
          status: 409,
        })
      }

      const existing = mockData.lesson
      if (existing && existing.snapshot.status === 'active') {
        return {
          lesson_id: existing.lessonId,
          created: false,
          snapshot: currentSnapshot(existing),
        }
      }
      const prompt = existing?.snapshot.prompt
      const next = prompt?.kind === 'summary' ? prompt.next : null
      if (request.resume_only || next?.kind === 'chapter_complete' ||
          (next?.kind === 'remedial') !== Boolean(request.remedial)) {
        throw new HttpApiError({
          code: 'chapter_not_available',
          message: '开课条件已变化，请返回目录。',
          retryable: false,
          status: 409,
        })
      }
      const lesson = createLesson(existing)
      mockData.lesson = lesson
      persist()
      const created = lesson.scenario !== 'expired'
      return {
        lesson_id: lesson.lessonId,
        created,
        snapshot: currentSnapshot(lesson),
      }
    },

    async regrade(lessonId: string, submissionId: string): Promise<Snapshot> {
      await sleep(100)
      syncFromStorage()
      if (!mockData.loggedIn) throw unauthorized()
      const lesson = mockData.lesson
      if (!lesson || lesson.lessonId !== lessonId) throw lessonNotFound()
      const snap = lesson.snapshot
      const row = snap.regrades?.find(item => item.submission_id === submissionId)
      const entry = snap.timeline.find(item => item.id === submissionId)
      const result = lesson.regradeResult
      if (!row || !result || entry?.kind !== 'practice') throw actionNotAllowed()
      if (row.status !== 'pending') return currentSnapshot(lesson)
      row.status = result.review ? 'review' : 'graded'
      row.feedback = result.review ? '待复核。原答已保留，暂不计分。' : result.feedback
      if (!result.review) row.verdict = result.verdict
      entry.feedback = row.feedback
      entry.verdict = row.verdict
      if (snap.status === 'active') snap.progress = updateKpProgress(lesson, row.verdict, row.attempt)
      const prompt = snap.prompt
      if (prompt?.kind === 'feedback' && prompt.stage === 'practice' &&
          snap.timeline.findLast(item => item.kind === 'practice') === entry) {
        prompt.feedback = row.feedback
        prompt.verdict = row.verdict
        const kp = snap.progress.kps[0]
        prompt.mastery = { level: kp.mastery, threshold: kp.threshold, evidence_n: kp.evidence_n }
        prompt.known = []
        prompt.next_step = '可以继续学习。'
      }
      snap.version++
      persist()
      return currentSnapshot(lesson)
    },

    async getState(lessonId: string): Promise<Snapshot> {
      await sleep(50)
      syncFromStorage()
      if (!mockData.loggedIn) throw unauthorized()
      const lesson = mockData.lesson
      if (!lesson || lesson.lessonId !== lessonId) throw lessonNotFound()
      return currentSnapshot(lesson)
    },

    async sendTurn(lessonId: string, action: StudentAction, handlers: TurnHandlers): Promise<void> {
      await sleep(20)
      syncFromStorage()
      if (!mockData.loggedIn) throw unauthorized()
      const lesson = mockData.lesson
      if (!lesson || lesson.lessonId !== lessonId) throw lessonNotFound()

      const record = lesson.idempotency[action.action_id]
      if (record) {
        if (record.status === 'running' || (lesson.running && lesson.running.actionId === action.action_id)) {
          throw new HttpApiError({
            code: 'turn_in_progress',
            message: '老师正在讲解，请稍候。',
            retryable: true,
            status: 409,
            retryAfterMs: 300,
          })
        }
        if (record.status === 'completed' || (record.status === 'failed' && lesson.snapshot.version > record.version)) {
          await sleep(60, handlers.signal)
          const snapshot = currentSnapshot(lesson)
          snapshot.in_progress_turn_id = null
          handlers.onEvent({
            type: 'turn_completed',
            turn_id: record.turnId,
            seq: (lesson.seq += 1),
            at_ms: Date.now(),
            snapshot,
            replayed: true,
          })
          persist()
          return
        }
        // failed and version did not advance: allow re-execution with the same action_id.
        delete lesson.idempotency[action.action_id]
      }

      if (lesson.running) {
        throw new HttpApiError({
          code: 'turn_in_progress',
          message: '老师正在讲解，请稍候。',
          retryable: true,
          status: 409,
          retryAfterMs: 300,
        })
      }

      if (action.expected_version !== lesson.snapshot.version) {
        throw new HttpApiError({
          code: 'version_conflict',
          message: '页面不是最新状态，已为你刷新。',
          retryable: false,
          status: 409,
          snapshot: currentSnapshot(lesson),
        })
      }

      validateAction(lesson, action)

      lesson.turnCounter += 1
      const turnId = `t_${lesson.lessonNumber}_${String(lesson.turnCounter).padStart(3, '0')}`
      lesson.running = { actionId: action.action_id, turnId }
      lesson.idempotency[action.action_id] = {
        status: 'running',
        turnId,
        version: lesson.snapshot.version,
      }

      let plan: TurnPlan
      try {
        plan = buildPlan(lesson, action)
      } catch (error) {
        lesson.running = null
        delete lesson.idempotency[action.action_id]
        persist()
        throw error
      }

      await emitTurn(lesson, action, turnId, plan, handlers, () => {
        persist()
      })
    },
  }
}
