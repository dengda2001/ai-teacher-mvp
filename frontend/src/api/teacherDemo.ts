import type {
  AiGenerationPreview,
  ReportAttempt,
  TeacherAuditQueue,
  TeacherAuditQueueItem,
  TeacherChapterContent,
  TeacherChapterListResponse,
  TeacherChapterSource,
  TeacherItemDetail,
  TeacherItemHistoryResponse,
  TeacherItemSummary,
  TeacherReviewAction,
  TeacherReviewHistoryRow,
  TeacherReviewInfo,
  TeacherReviewRequest,
  TeacherReviewResponse,
  TeacherReport,
  TeacherRoster,
  TeacherRuleFinding,
  TeacherStudentsResponse,
  TeacherVisual,
} from './contract'

export const demoRoster: TeacherRoster = {
  students: [{ id: '1', display_name: '林澈' }, { id: '2', display_name: '周宁' }],
  chapters: [
    { id: 'heat', title: '电流的热效应', subject: '物理' },
    { id: 'motion', title: '直线运动', subject: '物理' },
  ],
}

export function demoReport(student_id: string, chapter_id: string): TeacherReport {
  const base: ReportAttempt = {
    lesson_id: '1', question_id: '1', attempt: 1, at_ms: Date.UTC(2026, 11, 20, 10),
    stem: '一个 36 W 的电暖器工作 4 分钟，消耗多少焦耳的电能？写出计算过程。',
    submitted: '36 × 4 = 144 J', support: 'independent', verdict: 'incorrect',
  }
  const empty = student_id === '2' || chapter_id === 'motion'
  if (empty) return {
    student_id, chapter_id, totals: {},
    points: (chapter_id === 'motion' ? ['速度与位移', '加速度'] : ['电能与时间', '电功率']).map((title, i) => ({
      id: String(i), title, explanation_only: false, explained: false,
      status: 'untested', suggestion: '先安排一道独立短题，了解学生的思路。', attempts: [],
    })),
  }
  return {
    student_id, chapter_id, totals: { independent: 1, assisted: 1, incorrect: 1, pending: 1 },
    points: [
      {
        id: '1', title: '电能与时间', status: 'incorrect', explained: true, explanation_only: false,
        suggestion: '让学生逐项标注单位，核对时间换算后再代入。',
        attempts: [{ ...base, diagnosis: { category: 'unit', status: 'revised', source: 'clarification', evidence: '我把 4 分钟直接当成了 4 秒' } }],
      },
      {
        id: '2', title: '电功率', status: 'assisted', explained: true, explanation_only: false,
        suggestion: '撤去提示，换一组电压与电流，让学生独立计算。',
        attempts: [{ ...base, question_id: '2', stem: '电压 12 V，电流 3 A，功率是多少？', submitted: '12 × 3 = 36 W', support: 'hint', verdict: 'correct' }],
      },
      {
        id: '3', title: '欧姆定律', status: 'independent', explained: true, explanation_only: false,
        suggestion: '隔天用一道新题验证能否迁移。',
        attempts: [{ ...base, question_id: '3', stem: '电压 12 V，电流 3 A，电阻是多少？', submitted: '4 Ω', verdict: 'correct' }],
      },
      {
        id: '4', title: '输电损耗', status: 'pending', explained: true, explanation_only: false,
        suggestion: '先核对原答，暂不作错因判断。',
        attempts: [{ ...base, question_id: '4', stem: '为什么远距离输电要用高电压？', submitted: '在功率相同的情况下，电压高，电流就小，输电线上的发热也更少。', verdict: 'needs_judge' }],
      },
      {
        id: '5', title: '家庭电路布局', status: 'explained', explained: true, explanation_only: true,
        suggestion: '请学生口述电路中火线与零线的作用。', attempts: [],
      },
      {
        id: '6', title: '保险丝与断路器', status: 'untested', explained: false, explanation_only: false,
        suggestion: '先安排一道独立短题，了解学生的思路。', attempts: [],
      },
    ],
  }
}

// ---------------------------------------------------------------------------
// Teacher workbench mock (audit / students / content library / AI entry).
// All data is synthetic. Audit writes mutate this in-memory store until reload.
// ---------------------------------------------------------------------------

export class DemoRequestError extends Error {
  status: number
  code: string
  details?: Record<string, unknown>

  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

const MOCK_CHAPTER_ID = 'ch23-heating-effect-of-an-electric-current'
const MOCK_CHAPTER_TITLE = '电流的热效应'
const MOCK_SUBJECT = '物理'
const MOCK_SOURCE_SHA = 'mock-source-sha256-ch23'
let mockClock = Date.UTC(2026, 11, 23, 8, 0, 0)
let mockReviewId = 1
const seenRequests = new Map<string, { item_version_id: number; action: string; note: string; review_id: number }>()

const kpHeat = {
  id: 'kp_1', kp_id: 1, anchor: 'heat', title: '电流的热效应', ordinal: 1,
  is_teachable: true, assessment_mode: 0, mode: 'evidence' as const, min_evidence: 2, threshold: 0.75,
}
const kpHome = {
  id: 'kp_2', kp_id: 2, anchor: 'home', title: '家庭电路与配电', ordinal: 2,
  is_teachable: true, assessment_mode: 0, mode: 'evidence' as const, min_evidence: 2, threshold: 0.75,
}
const kpWater = {
  id: 'kp_3', kp_id: 3, anchor: 'water', title: '水加热与效率', ordinal: 3,
  is_teachable: true, assessment_mode: 0, mode: 'evidence' as const, min_evidence: 2, threshold: 0.75,
}

const mockVisuals: TeacherVisual[] = [
  {
    id: 'v_1', kind: 'svg', url: '/assets/ch23-heating-effect-of-an-electric-current_1_svg.svg',
    description: '模拟图示 · 欧姆电阻的 I–V 直线', ordinal: 1,
    path: 'assets/ch23-heating-effect-of-an-electric-current_1_svg.svg', supported: true,
  },
  {
    id: 'v_2', kind: 'svg', url: '/assets/ch23-heating-effect-of-an-electric-current_2_svg.svg',
    description: '模拟图示 · 灯丝灯泡升温后曲线变缓', ordinal: 2,
    path: 'assets/ch23-heating-effect-of-an-electric-current_2_svg.svg', supported: true,
  },
]

const mockKpVisuals = (kpId: string) => (kpId === 'kp_1' ? mockVisuals : [])

function reviewInfo(opts: {
  status: number
  decision: string
  decidedBy: string
  exceptions: TeacherRuleFinding[]
  advisories?: TeacherRuleFinding[]
  rulesPassed?: string[]
  reviewNote?: string
  reviewedBy?: number | null
  reviewedAt?: number | null
  autoDecision?: string | null
}): TeacherReviewInfo {
  const statusLabels: Record<number, string> = {
    3: '待审', 4: '已通过', 5: '已驳回', 6: '已替代',
  }
  const reviewStatus = opts.status === 4
    ? 'approved'
    : opts.decision === 'teacher_changes_requested'
      ? 'changes_requested'
      : opts.status === 3 ? 'pending_review' : 'unknown'
  const statusLabelsForReview: Record<string, string> = {
    approved: '已通过', pending_review: '待审', changes_requested: '需修改',
  }
  const decisionLabels: Record<string, string> = {
    auto_approved: '规则自动通过', pending_review: '规则待审例外',
    teacher_approved: '教师已通过', teacher_changes_requested: '教师需修改',
    teacher_pending_review: '教师转待审',
  }
  return {
    status: opts.status,
    status_label: statusLabels[opts.status] ?? String(opts.status),
    is_current: opts.status === 4,
    item_status: 0,
    retired: false,
    review_status: reviewStatus,
    review_status_label: statusLabelsForReview[reviewStatus] ?? reviewStatus,
    decision: opts.decision,
    decision_label: decisionLabels[opts.decision] ?? opts.decision,
    decided_by: opts.decidedBy,
    rule_set: 'import-review-v1',
    checks: {
      stem_answer_present: 'pass',
      answer_spec_scorable: 'pass',
      scorable_item: 'pass',
      ...(opts.exceptions.length ? { review_rules: 'fail' } : { review_rules: 'pass' }),
    },
    rules_passed: opts.rulesPassed ?? [
      'stem_answer_present', 'answer_spec_scorable', 'scorable_item',
    ],
    exceptions: opts.exceptions,
    advisories: opts.advisories ?? [],
    checksum: `sha256:mock-${opts.decision}`,
    source_sha256: MOCK_SOURCE_SHA,
    auto_decision: opts.autoDecision ?? null,
    auto_decided_by: opts.autoDecision ? 'auto_rules' : null,
    teacher_action: null,
    reviewed_by: opts.reviewedBy ?? null,
    reviewed_at: opts.reviewedAt ?? Date.UTC(2026, 11, 23, 7, 0, 0),
    review_note: opts.reviewNote ?? null,
  }
}

function makeItem(opts: {
  versionId: number
  number: number
  kind: 'practice' | 'example'
  kp: typeof kpHeat
  title: string
  stem: string
  answerType: number
  answerTypeName: string
  answer: string
  answerSpec: Record<string, unknown>
  inputSpec: Record<string, unknown>
  steps: string[]
  pending?: TeacherRuleFinding[]
  advisories?: TeacherRuleFinding[]
  reviewNote?: string
}): TeacherItemDetail {
  const pending = opts.pending ?? []
  const status = pending.length ? 3 : 4
  const decision = pending.length ? 'pending_review' : 'auto_approved'
  const label = opts.kind === 'example' ? `例 ${opts.number}` : `Q${opts.number}`
  const reviewedAt = Date.UTC(2026, 11, 23, 7, 0, 0)
  const review = reviewInfo({
    status, decision, decidedBy: 'auto_rules', exceptions: pending,
    advisories: opts.advisories, reviewNote: opts.reviewNote, reviewedAt,
  })
  const code = `${MOCK_CHAPTER_ID}:${opts.kind === 'example' ? 'ex' : 'q'}:${opts.kp.anchor}:${opts.number}`
  return {
    id: `iv_${opts.versionId}`,
    item_version_id: opts.versionId,
    item_id: opts.versionId,
    code,
    kind: opts.kind,
    purpose: opts.kind === 'example' ? 0 : 1,
    number: opts.number,
    label,
    title: opts.title,
    chapter: {
      id: MOCK_CHAPTER_ID, code: MOCK_CHAPTER_ID, title: MOCK_CHAPTER_TITLE,
      subject: MOCK_SUBJECT, rel_path: 'data/source/ch23.html',
    },
    knowledge_point: opts.kp,
    stem: opts.stem,
    answer_type: opts.answerType,
    answer_type_name: opts.answerTypeName,
    gradeable: 1,
    status,
    is_current: status === 4,
    item_status: 0,
    retired: false,
    review_status: review.review_status,
    review_status_label: review.review_status_label,
    decision,
    decision_label: review.decision_label,
    decided_by: 'auto_rules',
    review_note: opts.reviewNote ?? null,
    reviewed_by: null,
    reviewed_at: reviewedAt,
    exceptions: pending,
    advisories: opts.advisories ?? [],
    rules_passed: review.rules_passed,
    checks: review.checks,
    rule_set: 'import-review-v1',
    checksum: `sha256:mock-${opts.versionId}`,
    media: [],
    source_refs: [{
      source: 'data/source/ch23.html', anchor: opts.kp.anchor,
      kind: opts.kind === 'example' ? 'worked_example' : 'question', number: opts.number,
    }],
    version: 1,
    answer: opts.answer,
    answer_spec: opts.answerSpec,
    input_spec: opts.inputSpec,
    solution_steps: opts.steps,
    explanation: null,
    media_checks: [],
    provenance: {
      title: opts.title, source: 'data/source/ch23.html', anchor: opts.kp.anchor,
      number: opts.number, item_kind: opts.kind, review,
    },
    source_locator: {
      source: 'data/source/ch23.html', anchor: opts.kp.anchor,
      kind: opts.kind === 'example' ? 'worked_example' : 'question',
      kind_label: opts.kind === 'example' ? '例题' : '练习', number: opts.number,
    },
    source_note: null,
    kp_visuals: mockKpVisuals(opts.kp.id),
    review,
    history: [],
  }
}

const mockItems: TeacherItemDetail[] = [
  makeItem({
    versionId: 1, number: 1, kind: 'example', kp: kpHeat, title: '电热器中的能量',
    stem: '一个 20 Ω 的电阻通过 2.0 A 电流 3.0 min，求电压、功率和产生的热量。',
    answerType: 3, answerTypeName: 'short_text',
    answer: 'V = IR = 40 V；P = I²R = 80 W；W = Pt = 14 400 J。',
    answerSpec: { type: 'short_text' },
    inputSpec: { kind: 'short_text' },
    steps: ['t = 3.0 × 60 = 180 s。', 'V = IR = 2.0 × 20 = 40 V。', 'P = I²R = 80 W。', 'W = Pt = 14 400 J。'],
  }),
  makeItem({
    versionId: 9, number: 1, kind: 'practice', kp: kpHeat, title: '小型电暖器',
    stem: '电压 12 V、电流 3.0 A，通电 4.0 min。求电阻 R、功率 P 和电能 W。',
    answerType: 0, answerTypeName: 'numeric',
    answer: 'R = 4.0 Ω；P = 36 W；t = 240 s；W = 8640 J。',
    answerSpec: {
      type: 'numeric',
      fields: [
        { key: 'R', label: 'Resistance', value: 4.0, unit: 'Ω', tolerance: 0.05 },
        { key: 'P', label: 'Power', value: 36.0, unit: 'W', tolerance: 0.5 },
        { key: 'W', label: 'Energy', value: 8640.0, unit: 'J', tolerance: 50.0 },
      ],
    },
    inputSpec: {
      kind: 'numeric',
      fields: [
        { key: 'R', label: 'Resistance', unit: 'Ω' },
        { key: 'P', label: 'Power', unit: 'W' },
        { key: 'W', label: 'Energy', unit: 'J' },
      ],
    },
    steps: ['R = V/I = 12/3.0 = 4.0 Ω。', 'P = VI = 36 W。', 't = 4.0 × 60 = 240 s。', 'W = Pt = 8640 J。'],
  }),
  makeItem({
    versionId: 10, number: 2, kind: 'practice', kp: kpHeat, title: '理解电阻',
    stem: 'Explain what is meant by resistance.',
    answerType: 3, answerTypeName: 'short_text',
    answer: '电阻是导体对电流的阻碍作用，R = V/I，单位是欧姆（Ω）。',
    answerSpec: { type: 'short_text' },
    inputSpec: { kind: 'short_text' },
    steps: ['说明阻碍作用。', '给出 R = V/I。', '单位 Ω。'],
    advisories: [{ rule: 'short_text_without_rubric', detail: '单问短答只有参考答案，没有显式评分点。' }],
  }),
  makeItem({
    versionId: 4, number: 7, kind: 'example', kp: kpHome, title: '并联支路电流',
    stem: '2.30 kW 水壶与 1.15 kW 加热器并联在 230 V，求电流与总电流。',
    answerType: 3, answerTypeName: 'short_text',
    answer: '水壶 10.0 A，加热器 5.0 A，总电流 15.0 A；断开后 5.0 A。',
    answerSpec: { type: 'short_text' },
    inputSpec: { kind: 'short_text' },
    steps: ['P = VI → I = P/V。', '10.0 A + 5.0 A = 15.0 A。'],
  }),
  makeItem({
    versionId: 13, number: 11, kind: 'practice', kp: kpHome, title: '多盏灯并联',
    stem: '6 盏 46 W 的灯并联在 230 V，求每盏灯电流、总电流和断一灯后的电流。',
    answerType: 0, answerTypeName: 'numeric',
    answer: '每盏 0.20 A；总 1.20 A；断一灯后 1.00 A。',
    answerSpec: {
      type: 'numeric',
      fields: [
        { key: 'I_each', label: 'Current per lamp', value: 0.2, unit: 'A', tolerance: 0.01 },
        { key: 'I_total', label: 'Total current', value: 1.2, unit: 'A', tolerance: 0.05 },
        { key: 'I_after', label: 'Current after one lamp fails', value: 1.0, unit: 'A', tolerance: 0.05 },
      ],
    },
    inputSpec: {
      kind: 'numeric',
      fields: [
        { key: 'I_each', label: 'Current per lamp', unit: 'A' },
        { key: 'I_total', label: 'Total current', unit: 'A' },
        { key: 'I_after', label: 'Current after one lamp fails', unit: 'A' },
      ],
    },
    steps: ['I = P/V = 46/230 = 0.20 A。', '6 × 0.20 = 1.20 A。', '5 × 0.20 = 1.00 A。'],
  }),
  makeItem({
    versionId: 14, number: 12, kind: 'practice', kp: kpHome, title: '追踪家庭供电',
    stem: '说明电能表和配电箱的作用，写出 live、neutral、earth 的颜色，并解释单极开关应接在哪里。',
    answerType: 3, answerTypeName: 'short_text',
    answer: '电能表测 kWh；配电箱分保护支路；live 棕、neutral 蓝、earth 绿黄；开关接 live。',
    answerSpec: { type: 'short_text' },
    inputSpec: { kind: 'short_text' },
    steps: ['电能表测量电能。', '配电箱分出受保护支路。', '颜色：棕/蓝/绿黄。', '开关串在 live 上。'],
    pending: [{ rule: 'multi_subpart_without_rubric', detail: '检测到 4 个小问，但没有逐问评分点。' }],
  }),
  makeItem({
    versionId: 8, number: 12, kind: 'example', kp: kpWater, title: '水壶效率',
    stem: '2.0 kW 水壶加热 0.50 kg 水从 20°C 到 80°C，效率 80%，求时间。',
    answerType: 3, answerTypeName: 'short_text',
    answer: 'ΔT = 60 K；E_useful = 125 400 J；W_input = 156 750 J；t = 78.4 s。',
    answerSpec: { type: 'short_text' },
    inputSpec: { kind: 'short_text' },
    steps: ['ΔT = 60 K。', 'E = mcΔT = 125 400 J。', 'W = E/0.80。', 't = W/P。'],
  }),
  makeItem({
    versionId: 21, number: 21, kind: 'practice', kp: kpWater, title: '最大加热水量',
    stem: '4.3 kWh 电能加热水，温升 55 K，并写出两条能量损失来源。',
    answerType: 0, answerTypeName: 'numeric',
    answer: 'W = 15 480 000 J；ΔT = 55 K；m = 67.3 kg；两条不同损失原因。',
    answerSpec: {
      type: 'numeric',
      fields: [
        { key: 'W', label: 'Electrical energy', value: 15480000, unit: 'J', tolerance: 500000 },
        { key: 'delta_T', label: 'Temperature rise', value: 55, unit: 'K', tolerance: 0.5 },
        { key: 'm', label: 'Maximum mass of water', value: 67.3, unit: 'kg', tolerance: 0.5 },
      ],
      written: [
        { key: 'reason1', label: 'Loss reason 1', rubric: '写出一个能量损失来源。', distinct_group: 'energy_losses' },
        { key: 'reason2', label: 'Loss reason 2', rubric: '写出另一个不同的能量损失来源。', distinct_group: 'energy_losses' },
      ],
    },
    inputSpec: {
      kind: 'numeric',
      fields: [
        { key: 'W', label: 'Electrical energy', unit: 'J' },
        { key: 'delta_T', label: 'Temperature rise', unit: 'K' },
        { key: 'm', label: 'Maximum mass of water', unit: 'kg' },
      ],
      written: [
        { key: 'reason1', label: 'Loss reason 1' },
        { key: 'reason2', label: 'Loss reason 2' },
      ],
    },
    steps: ['W = 4.3 × 3.6 × 10⁶ J。', 'ΔT = 65 − 10 = 55 K。', 'm = W/(cΔT) = 67.3 kg。'],
    pending: [
      { rule: 'intermediate_fields', detail: 'W 与 delta_T 为题干未要求的中间量。' },
      { rule: 'wide_tolerance', detail: 'W: tolerance 500000 是 15480000 的 3.23%。' },
    ],
  }),
  makeItem({
    versionId: 22, number: 22, kind: 'practice', kp: kpWater, title: '水壶效率计算',
    stem: '1.5 kW 水壶通电 120 s，加热 0.50 kg 水升温 70 K，求输入电能、有用能和效率。',
    answerType: 0, answerTypeName: 'numeric',
    answer: 'W_input = 180 000 J；ΔT = 70 K；E_water = 146 300 J；η = 81.3%。',
    answerSpec: {
      type: 'numeric',
      fields: [
        { key: 'W_input', label: 'Input energy', value: 180000, unit: 'J', tolerance: 500 },
        { key: 'delta_T', label: 'Temperature rise', value: 70, unit: 'K', tolerance: 0.5 },
        { key: 'E_water', label: 'Energy to water', value: 146300, unit: 'J', tolerance: 500 },
        { key: 'efficiency', label: 'Efficiency', value: 81.3, unit: '%', tolerance: 0.5 },
      ],
    },
    inputSpec: {
      kind: 'numeric',
      fields: [
        { key: 'W_input', label: 'Input energy', unit: 'J' },
        { key: 'delta_T', label: 'Temperature rise', unit: 'K' },
        { key: 'E_water', label: 'Energy to water', unit: 'J' },
        { key: 'efficiency', label: 'Efficiency', unit: '%' },
      ],
    },
    steps: ['W_input = 1500 × 120 = 180 000 J。', 'E = 0.50 × 4180 × 70 = 146 300 J。', 'η = 81.3%。'],
    pending: [{ rule: 'intermediate_fields', detail: 'delta_T 为中间量。' }],
  }),
  makeItem({
    versionId: 19, number: 19, kind: 'practice', kp: kpWater, title: '账单单位换算',
    stem: '把 4.3 kWh 换算成焦耳。',
    answerType: 0, answerTypeName: 'numeric',
    answer: 'W = 4.3 × 3.6 × 10⁶ = 15 480 000 J。',
    answerSpec: {
      type: 'numeric',
      fields: [
        { key: 'W', label: 'Energy', value: 15480000, unit: 'J', tolerance: 500000 },
      ],
    },
    inputSpec: { kind: 'numeric', fields: [{ key: 'W', label: 'Energy', unit: 'J' }] },
    steps: ['1 kWh = 3.6 × 10⁶ J。', 'W = 15.48 MJ。'],
    pending: [{ rule: 'wide_tolerance', detail: 'W: tolerance 500000 是 15480000 的 3.23%。' }],
  }),
]

const itemMap = new Map(mockItems.map(item => [item.item_version_id, item]))

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function parseMockItemId(raw: string): number {
  const text = raw.startsWith('iv_') ? raw.slice(3) : raw
  if (!/^[1-9][0-9]*$/.test(text)) {
    throw new DemoRequestError(400, 'invalid_input', '题目版本编号格式不合法。')
  }
  return Number(text)
}

function itemSummary(item: TeacherItemDetail): TeacherItemSummary {
  const { version: _version, answer: _answer, answer_spec: _answerSpec, input_spec: _inputSpec,
    solution_steps: _steps, explanation: _explanation, media_checks: _mediaChecks,
    provenance: _provenance, source_locator: _sourceLocator, source_note: _sourceNote,
    kp_visuals: _kpVisuals, review: _review, history: _history, ...summary } = item
  return clone(summary)
}

const mockBlocks = (anchor: string) => {
  if (anchor === 'home') {
    return [
      { id: 21, code: `${MOCK_CHAPTER_ID}:home:b1`, ordinal: 1, kind: 1, kind_name: 'heading',
        text: '家庭电路与配电', tex: null, payload: null, equation_id: null },
      { id: 22, code: `${MOCK_CHAPTER_ID}:home:b2`, ordinal: 2, kind: 2, kind_name: 'paragraph',
        text: '家庭供电使用 230 V 交流电，由 live、neutral 和 earth 三根导线组成，配电箱把供电分成多个受保护的支路。',
        tex: null, payload: null, equation_id: null },
      { id: 23, code: `${MOCK_CHAPTER_ID}:home:b3`, ordinal: 3, kind: 7, kind_name: 'table',
        text: 'Conductor colors', tex: null,
        payload: {
          caption: 'Conductor colors',
          headers: ['Conductor', 'Color', 'Function'],
          rows: [
            ['Live', 'Brown', 'Supplies energy to the appliance.'],
            ['Neutral', 'Blue', 'Provides the normal current return path.'],
            ['Earth', 'Green and yellow', 'Provides a protective path for fault current.'],
          ],
        }, equation_id: null },
    ]
  }
  if (anchor === 'water') {
    return [
      { id: 31, code: `${MOCK_CHAPTER_ID}:water:b1`, ordinal: 1, kind: 1, kind_name: 'heading',
        text: '水加热与效率', tex: null, payload: null, equation_id: null },
      { id: 32, code: `${MOCK_CHAPTER_ID}:water:b2`, ordinal: 2, kind: 2, kind_name: 'paragraph',
        text: '有用能 E_{water} = mcΔT，效率等于有用能与输入电能之比。实际加热时部分能量散失到容器和周围空气。',
        tex: null, payload: null, equation_id: null },
      { id: 33, code: `${MOCK_CHAPTER_ID}:water:b3`, ordinal: 3, kind: 6, kind_name: 'equation',
        text: 'E_{water} = mcΔT\nEfficiency = (E_{useful}/W_{input}) × 100%', tex: null,
        payload: { title: '', items: ['E_{water} = mcΔT', 'Efficiency = (E_{useful}/W_{input}) × 100%'] },
        equation_id: 3 },
    ]
  }
  return [
    { id: 1, code: `${MOCK_CHAPTER_ID}:heat:b1`, ordinal: 1, kind: 0, kind_name: 'eyebrow',
      text: 'Part 01', tex: null, payload: null, equation_id: null },
    { id: 2, code: `${MOCK_CHAPTER_ID}:heat:b2`, ordinal: 2, kind: 1, kind_name: 'heading',
      text: '电流的热效应', tex: null, payload: null, equation_id: null },
    { id: 3, code: `${MOCK_CHAPTER_ID}:heat:b3`, ordinal: 3, kind: 2, kind_name: 'paragraph',
      text: '电流通过导体时会把电能转化为内能。单位时间内产生的热量可以用 P = VI = I²R 计算。',
      tex: null, payload: null, equation_id: null },
    { id: 4, code: `${MOCK_CHAPTER_ID}:heat:b4`, ordinal: 4, kind: 4, kind_name: 'list_unordered',
      text: '电阻阻碍电流。\n功率是能量转移的速率。', tex: null,
      payload: { ordered: false, items: ['电阻阻碍电流。', '功率是能量转移的速率。'] },
      equation_id: null },
    { id: 5, code: `${MOCK_CHAPTER_ID}:heat:b5`, ordinal: 5, kind: 6, kind_name: 'equation',
      text: 'P = VI = I²R\nW = Pt = I²Rt', tex: null,
      payload: { title: '', items: ['P = VI = I²R', 'W = Pt = I²Rt'] }, equation_id: 1 },
    { id: 6, code: `${MOCK_CHAPTER_ID}:heat:b6`, ordinal: 6, kind: 7, kind_name: 'table',
      text: 'Symbols and units', tex: null,
      payload: {
        caption: 'Symbols and units',
        headers: ['Quantity', 'Symbol', 'Unit'],
        rows: [
          ['Current', 'I', 'ampere (A)'],
          ['Voltage', 'V', 'volt (V)'],
          ['Resistance', 'R', 'ohm (Ω)'],
          ['Power', 'P', 'watt (W)'],
          ['Energy', 'W', 'joule (J)'],
          ['Time', 't', 'second (s)'],
        ],
      }, equation_id: null },
  ]
}

const mockEquations = (anchor: string) => {
  if (anchor === 'home') return []
  if (anchor === 'water') {
    return [{
      id: 3, code: `${MOCK_CHAPTER_ID}:water:e1`, ordinal: 1, format: 0, format_name: 'plain',
      body: 'E_{water} = mcΔT\nEfficiency = (E_{useful}/W_{input}) × 100%',
      plain: 'E_{water} = mcΔT\nEfficiency = (E_{useful}/W_{input}) × 100%',
      alt_text: null, asset_path: null,
      text: 'E_{water} = mcΔT\nEfficiency = (E_{useful}/W_{input}) × 100%',
    }]
  }
  return [{
    id: 1, code: `${MOCK_CHAPTER_ID}:heat:e1`, ordinal: 1, format: 0, format_name: 'plain',
    body: 'P = VI = I²R\nW = Pt = I²Rt', plain: 'P = VI = I²R\nW = Pt = I²Rt',
    alt_text: null, asset_path: null, text: 'P = VI = I²R\nW = Pt = I²Rt',
  }]
}

export function demoStudentsOverview(): TeacherStudentsResponse {
  return {
    students: [
      { id: '1', display_name: '林澈', pending_count: 2, awaiting_review_count: 1 },
      { id: '2', display_name: '周宁', pending_count: 0, awaiting_review_count: 0 },
    ],
    chapters: demoRoster.chapters,
  }
}

export function demoContentChapters(): TeacherChapterListResponse {
  const pending = mockItems.filter(item => item.status === 3).length
  const approved = mockItems.filter(item => item.status === 4).length
  return {
    chapters: [{
      id: MOCK_CHAPTER_ID, code: MOCK_CHAPTER_ID, title: MOCK_CHAPTER_TITLE, subject: MOCK_SUBJECT,
      rel_path: 'data/source/ch23.html', kp_count: 3, item_count: mockItems.length,
      pending_count: pending, approved_count: approved, source_available: true,
    }],
  }
}

export function demoChapterContent(chapterCode: string): TeacherChapterContent {
  if (chapterCode !== MOCK_CHAPTER_ID && chapterCode !== 'ch23') {
    throw new DemoRequestError(404, 'chapter_not_found', '章节不存在或尚未发布。')
  }
  const kps = [kpHeat, kpHome, kpWater].map(kp => {
    const items = mockItems.filter(item => item.knowledge_point?.id === kp.id).map(itemSummary)
    const examples = items.filter(item => item.kind === 'example').length
    const practices = items.filter(item => item.kind === 'practice').length
    const pending = items.filter(item => item.status === 3).length
    const blocks = mockBlocks(kp.anchor)
    return {
      ...kp,
      code: `${MOCK_CHAPTER_ID}#${kp.anchor}`,
      is_required: true,
      threshold: kp.threshold,
      min_evidence: kp.min_evidence,
      assessment_mode: kp.assessment_mode,
      blocks,
      equations: mockEquations(kp.anchor),
      visuals: mockKpVisuals(kp.id),
      items,
      counts: { examples, practices, pending },
    }
  })
  return {
    id: MOCK_CHAPTER_ID, code: MOCK_CHAPTER_ID, title: MOCK_CHAPTER_TITLE,
    subject: MOCK_SUBJECT, rel_path: 'data/source/ch23.html', source_available: true,
    knowledge_points: kps,
  }
}

export function demoItemDetail(rawId: string): TeacherItemDetail {
  const id = parseMockItemId(rawId)
  const item = itemMap.get(id)
  if (!item) throw new DemoRequestError(404, 'item_not_found', '题目不存在或所在章节未发布。')
  return clone(item)
}

export function demoItemHistory(rawId: string): TeacherItemHistoryResponse {
  const id = parseMockItemId(rawId)
  const item = itemMap.get(id)
  if (!item) throw new DemoRequestError(404, 'item_not_found', '题目不存在或所在章节未发布。')
  return { item_version_id: id, history: clone(item.history) }
}

export function demoAuditQueue(chapterCode?: string | null): TeacherAuditQueue {
  if (chapterCode && chapterCode !== MOCK_CHAPTER_ID && chapterCode !== 'ch23') {
    throw new DemoRequestError(404, 'chapter_not_found', '章节不存在或尚未发布。')
  }
  const all = mockItems
  const queueItems: TeacherAuditQueueItem[] = all
    .filter(item => item.status === 3)
    .map(item => ({ ...itemSummary(item), history: clone(item.history), last_review: item.history.at(-1) ?? null }))
  const counts = {
    total: all.length,
    auto_approved: all.filter(item => item.decision === 'auto_approved').length,
    teacher_approved: all.filter(item => item.decision === 'teacher_approved').length,
    pending_review: all.filter(item => item.status === 3).length,
    rejected: 0,
    retired: 0,
  }
  return {
    rule_set: 'import-review-v1',
    chapter_code: chapterCode ?? null,
    chapters: [{ id: MOCK_CHAPTER_ID, title: MOCK_CHAPTER_TITLE, subject: MOCK_SUBJECT }],
    counts,
    items: queueItems,
  }
}

export function demoChapterSource(chapterCode: string): TeacherChapterSource {
  if (chapterCode !== MOCK_CHAPTER_ID && chapterCode !== 'ch23') {
    throw new DemoRequestError(404, 'chapter_not_found', '章节不存在或尚未发布。')
  }
  const html = `<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>模拟原教材</title>
<style>body{font-family:system-ui;padding:24px;line-height:1.7}h1{color:#163c6b}</style></head>
<body><h1>模拟原教材预览</h1>
<p>这是模拟模式下的原教材片段。真实模式会读取主库章节对应的源 HTML，并在沙箱 iframe 中显示；脚本不会运行。</p>
<section id="heat"><h2>Heat and electrical power</h2><p>P = VI = I²R，W = Pt。</p></section>
<section id="home"><h2>Domestic circuits</h2><p>Live 棕、Neutral 蓝、Earth 绿黄。</p></section>
<section id="water"><h2>Heating water</h2><p>E = mcΔT。</p></section>
<script>document.body.dataset.scriptRan = '1'</script></body></html>`
  return {
    chapter: { id: MOCK_CHAPTER_ID, title: MOCK_CHAPTER_TITLE },
    path: 'data/source/ch23.html',
    bytes: html.length,
    sha256: MOCK_SOURCE_SHA,
    html,
  }
}

const labels: Record<TeacherReviewAction, string> = {
  approve: '通过', changes_requested: '需修改', pending_review: '转待审',
}

function statusLabel(status: number): string {
  return ({ 3: '待审', 4: '已通过', 5: '已驳回', 6: '已替代' } as Record<number, string>)[status] ?? String(status)
}

export function demoReview(rawId: string, request: TeacherReviewRequest): TeacherReviewResponse {
  const id = parseMockItemId(rawId)
  const item = itemMap.get(id)
  if (!item) throw new DemoRequestError(404, 'item_not_found', '题目不存在或所在章节未发布。')
  const action = request.action
  if (!(action in labels)) {
    throw new DemoRequestError(400, 'invalid_input', '未知的审核动作。', { field: 'action' })
  }
  const note = (request.note ?? '').trim()
  if (action !== 'approve' && !note) {
    throw new DemoRequestError(400, 'invalid_input', '需修改或转待审时必须填写原因。', { field: 'note' })
  }
  if (note.length > 2000) {
    throw new DemoRequestError(400, 'invalid_input', '备注不能超过 2000 个字符。', { field: 'note' })
  }
  if (request.request_id) {
    const existing = seenRequests.get(request.request_id)
    if (existing) {
      const same = existing.item_version_id === id && existing.action === action && existing.note === note
      if (!same) throw new DemoRequestError(409, 'idempotency_conflict', '该 request_id 已用于不同的审核请求。')
      return { replayed: true, review_id: existing.review_id, item: demoItemDetail(rawId) }
    }
  }
  const latestReviewId = item.history.at(-1)?.id ?? 0
  if (request.expected_status !== undefined && request.expected_status !== item.status) {
    throw new DemoRequestError(409, 'review_conflict', '题目审核状态已变化，请刷新后重试。', {
      current_status: item.status, current_is_current: item.is_current,
      latest_review_id: latestReviewId, reason: 'status_changed',
    })
  }
  if (request.expected_review_id !== undefined && request.expected_review_id !== latestReviewId) {
    throw new DemoRequestError(409, 'review_conflict', '题目已有新的审核记录，请刷新后重试。', {
      current_status: item.status, current_is_current: item.is_current,
      latest_review_id: latestReviewId, reason: 'history_changed',
    })
  }
  const prevStatus = item.status
  const prevCurrent = item.is_current
  const prevDecision = item.decision
  const newStatus = action === 'approve' ? 4 : 3
  const newCurrent = action === 'approve'
  const newDecision = action === 'approve'
    ? 'teacher_approved'
    : action === 'changes_requested' ? 'teacher_changes_requested' : 'teacher_pending_review'
  const now = mockClock
  mockClock += 60_000
  const autoDecision = item.review.auto_decision ?? (item.decided_by !== 'teacher' ? item.decision : null)
  const updatedReview: TeacherReviewInfo = {
    ...item.review,
    status: newStatus,
    status_label: statusLabel(newStatus),
    is_current: newCurrent,
    review_status: action === 'approve' ? 'approved' : action === 'changes_requested' ? 'changes_requested' : 'pending_review',
    review_status_label: action === 'approve' ? '已通过' : action === 'changes_requested' ? '需修改' : '待审',
    decision: newDecision,
    decision_label: action === 'approve' ? '教师已通过' : action === 'changes_requested' ? '教师需修改' : '教师转待审',
    decided_by: 'teacher',
    auto_decision: autoDecision,
    auto_decided_by: autoDecision ? 'auto_rules' : null,
    teacher_action: action,
    reviewed_by: 1,
    reviewed_at: now,
    review_note: note || 'teacher approved',
  }
  item.status = newStatus
  item.is_current = newCurrent
  item.review_status = updatedReview.review_status
  item.review_status_label = updatedReview.review_status_label
  item.decision = newDecision
  item.decision_label = updatedReview.decision_label
  item.decided_by = 'teacher'
  item.reviewed_by = 1
  item.reviewed_at = now
  item.review_note = note || 'teacher approved'
  item.review = updatedReview
  item.provenance = { ...item.provenance, review: updatedReview }
  const historyId = mockReviewId
  mockReviewId += 1
  const row: TeacherReviewHistoryRow = {
    id: historyId,
    item_version_id: id,
    reviewer_id: 1,
    reviewer_name: '演示教师',
    action,
    action_label: labels[action],
    prev_status: prevStatus,
    prev_status_label: statusLabel(prevStatus),
    new_status: newStatus,
    new_status_label: statusLabel(newStatus),
    prev_is_current: prevCurrent,
    new_is_current: newCurrent,
    prev_decision: prevDecision,
    new_decision: newDecision,
    note: note || null,
    request_id: request.request_id ?? null,
    created_at: now,
  }
  item.history.push(row)
  if (request.request_id) {
    seenRequests.set(request.request_id, { item_version_id: id, action, note, review_id: historyId })
  }
  return { replayed: false, review_id: historyId, item: demoItemDetail(rawId) }
}

export const demoAiPreview: AiGenerationPreview = {
  stage: 'planned',
  notice: 'AI 出题仍处于规划阶段：本页只展示入口、契约与示例数据，不创建数据库表、不写入题目、不调用模型。',
  steps: [
    { id: 't36', title: '练习缺口识别', description: '先查已审核题库，按学科、知识点、教学用途、难度和已见题族汇总缺口；库存足够时零生成。' },
    { id: 't37', title: '候选题生成', description: '按缺口与教材依据生成题干、分问、解法、分值、容差和来源，并记录模型、提示词版本与成本预算。' },
    { id: 't38', title: '独立解题与自审', description: '隔离参考答案独立求解，再做程序校验与教学审核；错误答案、歧义、漏问和缺图都会拦截。' },
    { id: 't39', title: '题族去重与教师审核', description: '标记重复、同源变式和难度偏差，提供对照、修改、驳回、批准与版本历史；教师批准后才可进入题池。' },
    { id: 't40', title: '投放与效果验证', description: '按补救、巩固、迁移和延迟复习投放，统计效果并支持停用和回退；无可用题时课堂照常进行。' },
  ],
  drafts: [
    {
      id: 'draft-demo-1', title: '电热水壶效率（同源变式）', knowledge_point: 'water',
      kind: 'numeric + written', summary: '示例卡片：给定功率与质量，求效率并写出两条热损失。',
      status: 'planned',
    },
    {
      id: 'draft-demo-2', title: '家庭电路故障判断', knowledge_point: 'home',
      kind: 'short_text', summary: '示例卡片：根据故障现象判断漏电保护器动作原因。',
      status: 'planned',
    },
  ],
}
