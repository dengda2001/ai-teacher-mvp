/**
 * AI Teacher · 学生端前端接口契约（v2 · M1a · 批2 定稿）
 *
 * 配套文档：docs/frontend-api.md
 * 事件样例：docs/frontend-contract/fixtures/*.jsonl
 *
 * 约定：
 * - 所有时间均为 Unix epoch 毫秒（UTC）；前端用快照里的 server_time_ms 校准倒计时，不信任本地时钟。
 * - 所有 ID 对外按不透明字符串处理，前端不要解析其结构。
 * - 视图模型（view model）由后端 API 适配层产出；前端不接触图节点名与原始 interrupt payload。
 * - 开课 `POST /api/lessons` 为纯 JSON（返回 OpenLessonResponse，不是 SSE）；turn 走
 *   `POST /api/lessons/{lesson_id}/turn` 的「单请求 SSE（服务器推送事件，Server-Sent Events）」，
 *   每条 data 行是本文件里的 TurnEvent JSON（不含已移除的 lesson_opened）。
 * - 首轮省略 prompt 的 active 课次由前端发送 `start` 动作（自动，带 action_id/expected_version）驱动。
 * - 认证：同源 BFF HttpOnly + SameSite=Lax 会话 cookie；M1a 开发环境用 dev-only 登录端点建立会话。
 * - 未知枚举值/字段的兜底：未知 TurnEvent.type 忽略并记日志；未知 Prompt.kind、InputSpec.kind、
 *   TimelineEntry.kind、StreamHeader.kind、PromptAction.id 不崩溃（占位/仅忽略该动作/按钮禁用提交）。
 */

export type EpochMs = number;

// ---------------------------------------------------------------------------
// 1. 学生动作（请求体）
// ---------------------------------------------------------------------------

/**
 * 学生可发出的动作类型。
 * - `start` 仅 API 适配层用于触发首轮图执行（首次 graph invocation / 新 thread），
 *   **不是**后端 EventType，也不会作为 interrupt resume dict 传给图；
 * - 其余动作对应后端 runtime/teaching/events.py 的 EventType。
 */
export type ActionType =
  | 'start' // 仅 API 适配层触发首轮图执行（非后端 EventType；仅 active 且 prompt==null 且 in_progress_turn_id==null）
  | 'submit' // 提交答案
  | 'question' // 向老师提问
  | 'hint' // 要下一级提示（仅 practice）
  | 'continue' // 继续下一步 / 下一段
  | 'retry' // 再做一次当前练习题（仅反馈后且 actions 含 retry；attempt < MAX_ATTEMPTS）
  | 'skip' // 跳过例题直接看解答（example）；讲解停顿处跳过剩余讲解进入例题/练习（explain）
  | 'rephrase' // 请老师换种讲法重讲当前段（仅 explain ContinuePrompt，服务端映射为 question 固定文本）
  | 'check_step'; // 请老师只检查当前一步草稿（仅 practice/example QuestionPrompt，服务端映射为 question）

export interface ActionBase {
  /** 客户端生成的幂等键（UUID，推荐 crypto.randomUUID()）；同一逻辑操作重试必须复用同一个值。 */
  action_id: string;
  /** 发起动作时看到的快照 version；服务端用它做乐观锁校验，落后返回 409 version_conflict。 */
  expected_version: number;
}

export type StudentAction =
  /** 仅当快照 status=="active" && prompt==null && in_progress_turn_id==null 时合法；否则 400 action_not_allowed（同 action_id 已完成则回放）。 */
  | (ActionBase & { type: 'start' })
  | (ActionBase & {
      type: 'submit';
      /** 结构化输入；由后端适配层按字段序列化成判分器格式。 */
      input: StudentInput;
      /** 可选：从题目出现的时刻到提交的用时（秒），用于分析，不影响判分。 */
      think_s?: number;
    })
  | (ActionBase & { type: 'question'; text: string })
  | (ActionBase & { type: 'hint' })
  | (ActionBase & { type: 'continue' })
  | (ActionBase & { type: 'retry' })
  | (ActionBase & { type: 'skip' })
  | (ActionBase & { type: 'rephrase' })
  | (ActionBase & {
      type: 'check_step';
      /** 前端由当前题目草稿组成的单步描述（可选，≤1000 字）；省略/空由服务端使用通用第一步检查文本。 */
      draft?: string;
    });

// ---------------------------------------------------------------------------
// 2. 学生输入（提交值）与输入规格（题目描述）
// ---------------------------------------------------------------------------

/**
 * 学生提交的值。
 * 支持 numeric、short_text 和 multi_part。choice 仅用于小问。
 * 输入校验（M1a 定稿）：
 * - numeric：`values` 必须包含 `input.fields[].key` 的全部键（缺键或多余未知键 → 400 invalid_input）；
 *   每个数值字段都必须是非空白字符串，整段可解析为数值或算式，可带兼容单位。字段值非法时返回 400 `invalid_input`，`details.field` 指明字段，不扣作答机会。
 * - short_text：`text` 必须是字符串，纯空白（trim 后为空）→ 400 invalid_input。
 * - 混合题的 input.written[].key 同样平铺在 values 中，每项最多 1000 字符，可缺省或留空，仅交计算最多得部分分。
 * - 任一必填答案字段 trim 后为空时，前端禁用提交。
 */
export interface NumericInput {
  kind: 'numeric';
  /** 字段 key → 学生输入原文，如 "4.0"、"3.6e3"、"2*3*2 J"。服务端记录原始字符串。 */
  values: Record<string, string>;
}

export interface ShortTextInput {
  kind: 'short_text';
  /** 答案原文；纯空白会被服务端拒绝（400 invalid_input）。 */
  text: string;
}

/** M2 预留（answer_type=1）：符号/表达式输入。 */
export interface SymbolicInput {
  kind: 'symbolic';
  /** 学生输入的表达式原文（如 "v^2/r"）；M1a 不会出现。 */
  expression: string;
}

/** 小问选择题。selected 是选项 id 数组；单选长度为 1。 */
export interface ChoiceInput {
  kind: 'choice';
  selected: string[];
}

/** 未作答的小问可省略。parts 的 key 是 part id，值是该小问自己的输入。 */
export interface MultiPartInput {
  kind: 'multi_part';
  parts: Record<string, StudentInput>;
}

export type StudentInput =
  | NumericInput
  | ShortTextInput
  | SymbolicInput
  | ChoiceInput
  | MultiPartInput;

/** M1a 前端必须实现的输入类型（其他联合分支遇到时显示「暂不支持此题型」并禁用提交）。 */
export type SupportedStudentInput = NumericInput | ShortTextInput | MultiPartInput;

export interface NumericFieldSpec {
  /** 提交时 values 的键，如 "R"；后端按它映射回判分器字段。 */
  key: string;
  /** 展示给学生看的字段名，如 "Resistance"。 */
  label: string;
  /** 单位（仅展示），如 "Ω"。 */
  unit?: string;
  /** 可选数值格式提示。前端使用文本键盘（inputmode="text"），方便输入算式和单位。 */
  input_mode?: 'decimal' | 'integer';
}

export interface NumericInputSpec {
  kind: 'numeric';
  /** 字段列表；单字段题也是一个元素的数组。不包含正确答案/容差。 */
  fields: NumericFieldSpec[];
  /** 每项对应一段文字，键与数值字段互不重复。 */
  written?: Array<{ key: string; label: string }>;
  /** 是否允许科学计数法字符串（M1a 判分器已支持 1.5e3，默认 true）。 */
  allow_scientific?: boolean;
}

export interface ShortTextInputSpec {
  kind: 'short_text';
  placeholder?: string;
  max_length?: number;
}

/** M2 预留（answer_type=1）：符号/表达式输入规格。 */
export interface SymbolicInputSpec {
  kind: 'symbolic';
  placeholder?: string;
  max_length?: number;
}

export interface ChoiceOptionSpec {
  /** 选项 id（不是字母/序号，前端原样回传）。 */
  id: string;
  label: string;
}

/** 服务端只下发选项，不在 prompt 中标记哪个正确。 */
export interface ChoiceInputSpec {
  kind: 'choice';
  options: ChoiceOptionSpec[];
  multiple?: boolean;
}

export interface MultiPartPartSpec {
  id: string;
  label: string;
  marks: number;
  input: Omit<NumericInputSpec, 'written'> | ShortTextInputSpec | ChoiceInputSpec;
}

/** 单层多小问，每个 part 有独立输入规格。 */
export interface MultiPartInputSpec {
  kind: 'multi_part';
  parts: MultiPartPartSpec[];
}

export type InputSpec =
  | NumericInputSpec
  | ShortTextInputSpec
  | SymbolicInputSpec
  | ChoiceInputSpec
  | MultiPartInputSpec;

// ---------------------------------------------------------------------------
// 3. 判分与掌握度
// ---------------------------------------------------------------------------

/**
 * 判分结论（字符串枚举，前端负责中文标签映射）。
 * correct=正确；incorrect=错误；partial=部分正确（按错计）；needs_judge=无法自动判定（不计分）；
 * error=判分服务出错（不计分）；not_graded=未判分。
 */
export type Verdict =
  | 'correct'
  | 'incorrect'
  | 'partial'
  | 'needs_judge'
  | 'error'
  | 'not_graded';

export interface MasteryView {
  /** 0–1 的掌握度估计（level）。 */
  level: number;
  /** 通过阈值。 */
  threshold: number;
  /** 已计入的证据数（首次作答数）。 */
  evidence_n: number;
  /** 状态：pending 未学 / current 进行中 / passed 已通过 / abandoned 已放弃。 */
  status?: KpStatus;
}

// ---------------------------------------------------------------------------
// 4. 视图模型：Prompt（固定交互区渲染的唯一依据）
// ---------------------------------------------------------------------------

/**
 * 已知动作 id；服务端以后可能新增。前端遇到未知 id 保持容器不崩：忽略/占位，
 * 不把它当作已知动作执行，也不因未知动作禁用其他有效动作（提交仍须由当前输入有效性决定）。
 */
export type PromptActionId =
  | 'submit'
  | 'question'
  | 'hint'
  | 'continue'
  | 'retry'
  | 'skip'
  | 'rephrase'
  | 'check_step';

/** 服务端明确下发的可用按钮；前端只渲染这里列出的动作，顺序即展示顺序。 */
export interface PromptAction {
  id: PromptActionId;
  /** 中文按钮文案，由服务端下发（例如「继续下一段」「给点提示」「再试一次」）。 */
  label: string;
  variant: 'primary' | 'secondary' | 'ghost';
}

export interface Deadline {
  /** lesson=本节 40 分钟时间盒；review=复习题 5 分钟截止。 */
  kind: 'lesson' | 'review';
  at_ms: EpochMs;
}

/**
 * 题目类 prompt（复习 / 例题 / 练习题共用）。
 * stage 决定呈现差异：
 * - review：有 progress 与 deadline，无 hint，无 skip，无 check_step；
 * - example：有 skip 与 check_step；提交只看自检结果，不计掌握度；无 progress；
 * - practice：有 progress、hint 与 check_step；提交后进入判分反馈。
 */
export interface QuestionPrompt {
  kind: 'question';
  /**
   * 本次 prompt 实例 id；同一道题因追问/提示/到点重停重新下发时 prompt_id 会变化，question_id 不变。
   * 仅作实例/版本标识（用于 reducer 对齐、日志），**绝不用作表单 key 或清空依据**。
   */
  prompt_id: string;
  stage: 'review' | 'example' | 'practice';
  /**
   * 题目版本 id（item_version id 的不透明字符串）；用于与 timeline 条目对齐。
   * 表单状态身份以 `question_id`（+ form epoch/attempt）为准：
   * - 新 question_id → 清空输入与提示；
   * - hint / question 追问后回到同题 → 保留输入与提示；
   * - retry（同 question_id、attempt.current 递增）→ **保留已输入值、清空提示区**（对应图 hint_level=0 / hint_text=None）。
   */
  question_id: string;
  kp_id: string | null;
  kp_title?: string;
  /** 题干纯文本，保留换行；M1a 不做公式排版。 */
  stem: string;
  input: InputSpec;
  /**
   * 第几题 / 共几题（**1-based 展示序号**）。
   * - review：适配层把图 payload 的 0-based `index` 转成 `index+1`；
   * - practice：图 payload 的 `index` 已是 1-based；
   * - example：无 progress（不出现）。
   */
  progress?: { index: number; total: number };
  /** 当前已展示的最高一级提示（practice 专用；hint_level=0 时为 null）。其他 stage 恒为 null。 */
  hint: { level: number; text: string } | null;
  /**
   * 仅 review 题出现；若存在必须与 Snapshot.deadlines 中 kind="review" 的条目 at_ms 相等。
   * 适配层只在当前 prompt 处于 review 阶段时下发 review deadline，避免泄漏过期的 review_deadline_ms。
   */
  deadline?: Deadline;
  /** 历史已用提示（practice 专用，用于回看；按 level 升序）。 */
  hints?: Array<{ level: number; text: string }>;
  /**
   * 当前题第几次作答与上限（practice 重试后透出）。
   * 若图 payload 未携带该字段，适配层从 `state.answer_attempt`（或等价图状态）读取后下发。
   */
  attempt?: { current: number; max: number };
  actions: PromptAction[];
}

/** 讲解某一段之后的停顿：学生选继续或提问。 */
export interface ContinuePrompt {
  kind: 'continue';
  prompt_id: string;
  stage: 'explain';
  kp_id: string | null;
  kp_title?: string;
  /** 主按钮文案（如「继续下一段」「进入例题」「继续学习」）。 */
  label: string;
  actions: PromptAction[];
}

/**
 * 判分反馈之后的停顿：展示反馈与继续/重试/提问按钮。
 * 两个来源：
 * - stage:"practice"：`student_turn(last_node="grade")`，练习题判分后；
 * - stage:"review"：`student_turn(last_node="review_feedback")`，复习题提交后（图已加反馈门）。
 *   review 答题不计入掌握度，因此 `mastery` 省略（undefined）；`actions` 只含 `continue`（primary）
 *   与 `question`（ghost），**从不**含 retry/hint。反馈后追问（question）可讨论答案，回答完返回同一
 *   FeedbackPrompt 门；`continue` 进入下一道 review 题（同 turn 立即下发）或最后一道后进入
 *   `review_end` → `explain_kp`（同 turn 流式讲解）。
 */
export interface FeedbackPrompt {
  support?: PracticeSupport;
  clarification?: string;
  kind: 'feedback';
  prompt_id: string;
  /** 反馈所属阶段；必填。 */
  stage: 'practice' | 'review';
  /**
   * 刚作答的题目版本 id；可与 timeline 里的 practice/review 条目对应。
   * stage:"review" 时来自 `state.review_result.item_version_id`（或 `state.current_item_version_id`）。
   */
  question_id: string;
  verdict: Verdict;
  /** 判分细节（如需要检查的字段），可省略。 */
  detail?: string;
  /** 老师给学生的反馈正文（可能来自 LLM，也可能来自确定性提示）。 */
  feedback: string;
  /** 仅 stage:"practice" 提供；stage:"review" 恒省略（不计 mastery）。 */
  mastery?: MasteryView;
  /** 仅 stage:"review" 提供的 1-based 题目进度（第几题 / 共几题）。 */
  progress?: { index: number; total: number };
  /** 学生已会/已经完成的 1–2 条短句（服务端确定性生成，不含阈值/证据数值）；旧快照可缺省。 */
  known?: string[];
  /** 明确的学生下一步动作（与当前 actions 一致，不含阈值/证据数值）；旧快照可缺省。 */
  next_step?: string;
  actions: PromptAction[];
}

/**
 * 本节结束（summary 之后）：没有可发的 turn 动作。
 * Snapshot.status === "ended" 时 snapshot.prompt 必为 SummaryPrompt（不是 null）。
 */
export interface SummaryPrompt {
  kind: 'summary';
  prompt_id: string;
  lesson_status: 'ended';
  chapter_complete: boolean;
  /** 本节总结文本；当前图输出含原始整数 KP id，适配层应渲染为知识点标题或后处理。 */
  text: string;
  covered_kp_ids: string[];
  weak_kp_ids: string[];
  /** 本节分类。旧记录可能缺失，空数组表示该分类没有知识点。 */
  mastered_kp_ids?: string[];
  explained_kp_ids?: string[];
  unverified_kp_ids?: string[];
  lesson_evidence?: Record<string, Partial<Record<PracticeSupport, number>>>;
  unavailable_kp_ids?: string[];
  /** 结课时的章节累计快照。 */
  chapter_progress?: { mastered: number; total: number };
  /**
   * 下一步提示：前端按钮调用 POST /api/lessons（不是本课次 turn 动作）。
   * 只有 next_lesson、resume、remedial 可开课，targets 是知识点标题。
   */
  next: {
    kind: 'next_lesson' | 'chapter_complete' | 'resume' | 'remedial';
    label: string;
    targets?: string[];
    credit_cost?: number;
  } | null;
  actions: [];
}

/** 若服务端未来新增 Prompt.kind，前端必须走兜底占位（不崩溃），不要按未知字段强渲染。 */
export type Prompt =
  | QuestionPrompt
  | ContinuePrompt
  | FeedbackPrompt
  | SummaryPrompt;
export type KnownPromptKind = Prompt['kind'];

// ---------------------------------------------------------------------------
// 5. 视图模型：Timeline（课堂时间线）与 Snapshot（完整快照）
// ---------------------------------------------------------------------------

/** 图示/动画资源；svg 直接内联/引用渲染，html 用沙箱 iframe 渲染。 */
export interface VisualView {
  id: string;
  kind: 'svg' | 'html';
  /** 可访问 URL（同源 /assets/... 或绝对地址）。 */
  url: string;
  description?: string;
}

export interface EquationView {
  /** 公式文本（M1a 按纯文本展示）。 */
  text: string;
  format?: 'plain' | 'latex';
}

/** 老师讲解的一段（对应 explain_kp 的一次流式输出）。 */
export interface ExplainEntry {
  incomplete?: boolean;
  id: string;
  at_ms: EpochMs;
  kind: 'explain';
  kp_id: string;
  kp_title: string;
  segment_id: string;
  /** 1-based（适配层把图的 0-based segment_index 转成 1-based）。 */
  segment_index: number;
  segment_total: number;
  title?: string;
  goal?: string;
  text: string;
  visuals: VisualView[];
  equations: EquationView[];
}

/** 学生提问 + 老师流式回答的一轮（不论发生在哪个阶段）。 */
export interface FollowupEntry {
  incomplete?: boolean;
  id: string;
  at_ms: EpochMs;
  kind: 'followup';
  question: string;
  answer: string;
  /**
   * 提问发生时学生所在的阶段（不表示作答前/后；可见性由服务端提示词保证）。
   * 在复习反馈门（last_node="review_feedback"）的追问映射为 "feedback"（反馈后可见性，可讨论答案）。
   */
  stage: 'explain' | 'example' | 'practice' | 'review' | 'feedback';
  kp_id?: string;
}

/** 例题（提交自检或跳过看解答之后，含解答展示）。 */
export interface ExampleEntry {
  id: string;
  at_ms: EpochMs;
  kind: 'example';
  question_id: string;
  stem: string;
  input: InputSpec;
  /** 学生提交的结构化输入；skipped=true 时为 null。 */
  submitted: StudentInput | null;
  skipped: boolean;
  /** 提交自检时的判分结果（verdict/detail/score）；skip 时为 null。 */
  self_check: { verdict: Verdict; detail?: string; score?: number } | null;
  solution: { text: string; steps: string[] };
}

export interface GradedQuestionEntryBase {
  id: string;
  at_ms: EpochMs;
  question_id: string;
  stem: string;
  input: InputSpec;
  submitted: StudentInput;
  verdict: Verdict;
  detail?: string;
  feedback: string;
  /** 提交时第几次作答与上限（practice 重试后 attempt.current 递增；review 无重试，固定 attempt_no=1 → {current:1,max:1}）。 */
  attempt?: { current: number; max: number };
}

/** 已作答的练习题（计入掌握度）。 */
export interface PracticeEntry extends GradedQuestionEntryBase {
  kind: 'practice';
  support?: PracticeSupport;
  hint_level: number;
  hints: Array<{ level: number; text: string }>;
}

/** 已作答的复习题（不计掌握度；含 verdict/detail/feedback 信息；attempt 固定 {current:1,max:1}，review 不重试）。 */
export interface ReviewEntry extends GradedQuestionEntryBase {
  kind: 'review';
}

/** 本节总结。 */
export interface SummaryEntry extends Pick<SummaryPrompt, 'lesson_evidence' | 'unavailable_kp_ids'> {
  id: string;
  at_ms: EpochMs;
  kind: 'summary';
  text: string;
  chapter_complete: boolean;
  covered_kp_ids: string[];
  weak_kp_ids: string[];
  /** 本节分类。旧记录可能缺失，空数组表示该分类没有知识点。 */
  mastered_kp_ids?: string[];
  explained_kp_ids?: string[];
  unverified_kp_ids?: string[];
  /** 结课时的章节累计快照。 */
  chapter_progress?: { mastered: number; total: number };
}

/**
 * 未知 TimelineEntry.kind（后端新增类型时）前端忽略该条目或渲染轻量占位，不崩溃；
 * 刷新后仍以 snapshot.timeline 整体替换为准。
 */
export type TimelineEntry =
  | ExplainEntry
  | FollowupEntry
  | ExampleEntry
  | PracticeEntry
  | ReviewEntry
  | SummaryEntry;
export type KnownTimelineEntryKind = TimelineEntry['kind'];

export type PracticeSupport = 'independent' | 'hint' | 'question' | 'repeat' | 'unknown';
export type KpStatus = 'pending' | 'current' | 'passed' | 'abandoned';

export interface KpProgressView {
  correct_by_support?: Partial<Record<PracticeSupport, number>>;
  id: string;
  /** 1-based 展示序号（大纲排序）。 */
  ordinal: number;
  title: string;
  status: KpStatus;
  /** 0–1 掌握度。 */
  mastery: number;
  threshold: number;
  evidence_n: number;
  assessment_mode: 'evidence' | 'explanation_only';
}

/**
 * active=进行中（即使已过 ends_at 仍为 active，由前端倒计时派生过期态）；
 * ended=已结算结束（summary 后）；
 * expired=仅用于**显式过期**（如管理员/系统显式作废），不会因 overdue 自动把 active 改成 expired。
 */
export type LessonStatus = 'active' | 'ended' | 'expired';

export type LessonEndReason = 'completed' | 'timeout' | 'user_exit' | 'error';

/**
 * 完整界面快照：GET /api/lessons/{id}/state 直接返回它；
 * 每个 turn 的最后一条 turn_completed 事件携带最新快照。
 * 刷新/换设备时，前端只靠这份快照即可重建整个界面。
 */
export interface Snapshot {
  lesson_id: string;
  status: LessonStatus;
  /**
   * 单调递增的会话版本号；作为下一个动作的 expected_version。
   * 语义：每个**成功提交变更的非重放 turn**递增（通常 +1）；失败 turn 保持不变；
   * 幂等回放（replayed:true）与失败后检测到版本已推进的回放保持 snapshot.version 不变。
   * 版本校验在 action_id 幂等查找之后进行（旧 expected_version 的已应用动作重试得到回放而非 409）。
   */
  version: number;
  /** 生成快照时的服务端时间（epoch ms）；用于校准倒计时。 */
  server_time_ms: EpochMs;
  chapter: { id: string; title: string; subject?: string };
  lesson: {
    started_at_ms: EpochMs;
    ends_at_ms: EpochMs;
    status: LessonStatus;
    ended_reason?: LessonEndReason;
    /** T43.3 可选：本课次固定的共享计划版本与能力标识（旧快照可能没有该字段）。 */
    plan?: {
      mode: 'versioned' | 'legacy_limited';
      capability: 'structured' | 'limited';
      version_id?: number;
      plan_key?: string;
      rules_version?: string;
      language?: string;
      source_sha256?: string;
      structure_sha256?: string;
      asset_version?: string;
      reason?: string;
    };
  };
  progress: {
    kps: KpProgressView[];
    current_kp_id: string | null;
    chapter_complete: boolean;
    mastery_avg?: number;
  };
  /**
   * 当前可交互 prompt。
   * - `null` 出现在：`POST /api/lessons` 返回的初始 v1 快照（尚未发送 `start` 动作）、或首轮 turn
   *   正在执行/刚开始且尚无已提交 prompt 的瞬间（此时 `in_progress_turn_id` 通常非 null）。
   * - 首轮之后 turn 执行中，`GET state` 返回最近一次已提交快照并保留上次 prompt，直到终帧提交。
   * - `status === "ended"` 时恒为 SummaryPrompt（不为 null）。
   */
  prompt: Prompt | null;
  /** 按时间顺序排列的完整课堂记录（服务端组装；总是完整历史，不是片段，刷新后直接渲染）。 */
  timeline: TimelineEntry[];
  /** POST /api/lessons/{lesson_id}/regrade with {submission_id} returns the updated snapshot. */
  regrades?: Array<{
    submission_id: string;
    question_id: string;
    attempt: number;
    status: 'pending' | 'processing' | 'graded' | 'review';
    verdict: Verdict;
    feedback: string;
  }>;
  /**
   * 当前生效的倒计时截止点：active 课次总有 `{kind:"lesson"}`（即使已过 ends_at 仍返回 active，
   * deadline 为过去时刻，由前端派生过期态）；
   * 仅当当前 prompt 处于 review 阶段时额外有 `{kind:"review"}`（两者可同时存在、可能相等）。
   */
  deadlines: Deadline[];
  /**
   * 服务端正在执行某 turn 时给出其 turn_id（例如客户端已断流）；
   * GET state 在 turn 执行中返回最近已提交快照 + 本字段非 null；否则 null。
   */
  in_progress_turn_id: string | null;
}

// ---------------------------------------------------------------------------
// 6. SSE 事件（POST /api/lessons/{id}/turn 的响应体）
// ---------------------------------------------------------------------------

export interface StreamHeader {
  stream_id: string;
  /** 与快照 timeline 里最终条目的 id 相同，便于流式占位与终帧快照对齐。 */
  entry_id: string;
  kind: 'explain' | 'followup';
  // explain 专用元信息
  kp_id?: string;
  kp_title?: string;
  segment?: {
    id: string;
    /** 1-based（适配层把图的 0-based explain_index 转成 1-based）。 */
    index: number;
    total: number;
    title?: string;
    goal?: string;
  };
  visuals?: VisualView[];
  equations?: EquationView[];
  // followup 专用元信息
  /** 学生的问题原文（用于流式期间先显示问答气泡）。 */
  question?: string;
  /** 提问发生阶段。 */
  stage?: FollowupEntry['stage'];
  // 未知 kind：前端忽略该流（不占位/不崩溃），仍等待 turn_completed 对齐。
}

export interface EventEnvelope {
  /** 会话内单调递增的事件序号（SSE 的 id: 字段）；用于断线重放/去重。 */
  seq: number;
  at_ms: EpochMs;
}

export interface TurnEventBase extends EventEnvelope {
  turn_id: string;
}

export interface TurnStartedEvent extends TurnEventBase {
  type: 'turn_started';
  /**
   * 新执行 turn 的首个动作类型：
   * - 首轮由前端自动发送 `start` 动作（POST /api/lessons 返回 prompt:null 后）；
   * - 其余为 submit/question/hint/continue/retry/skip/rephrase/check_step。
   */
  action_type: ActionType;
  expected_version: number;
}

export interface StreamStartedEvent extends TurnEventBase {
  type: 'stream_started';
  stream: StreamHeader;
}

export interface StreamDeltaEvent extends TurnEventBase {
  type: 'stream_delta';
  /** 必须按 stream_id（并对应 entry_id）累积；同一 turn 可有多个流。 */
  stream_id: string;
  /** 一段增量文本（按到达顺序拼接）。 */
  text: string;
}

export interface StreamEndedEvent extends TurnEventBase {
  type: 'stream_ended';
  replacement_text?: string;
  stream_id: string;
}

/** 本 turn 停在了新的 prompt 上；若发送，内容必须与随后 turn_completed.snapshot.prompt 深相等。 */
export interface PromptEvent extends TurnEventBase {
  type: 'prompt';
  prompt: Prompt;
}

/** 流内错误（turn 执行失败等）；随后一定还有一条 turn_completed 携带最后已提交的快照。 */
export interface ErrorEvent extends TurnEventBase {
  type: 'error';
  error: ApiError;
}

export interface TurnCompletedEvent extends TurnEventBase {
  type: 'turn_completed';
  snapshot: Snapshot;
  /**
   * 仅重复 action_id 的**回放**响应出现且为 true：不重新执行图，只返回当前快照。
   * 回放流（HTTP 200 SSE）只包含这一条事件，没有 turn_started / stream_* / prompt / error（明确豁免
   * “新执行 turn 首事件为 turn_started”不变量）；`turn_id` 沿用原 turn_id，`seq` 为新的会话级
   * 单调递增序号，`snapshot.version` 不变。失败 turn 重试时若检测到 checkpoint/版本已推进，
   * 也以 `replayed:true` 返回当前快照。
   * 普通完成的 turn **省略**该字段（绝不发送 `replayed:false`）。
   */
  replayed?: boolean;
}

export type TurnEvent =
  | TurnStartedEvent
  | StreamStartedEvent
  | StreamDeltaEvent
  | StreamEndedEvent
  | PromptEvent
  | ErrorEvent
  | TurnCompletedEvent;

// ---------------------------------------------------------------------------
// 7. 错误模型
// ---------------------------------------------------------------------------

export interface ApiError {
  /** 机器可读错误码，例如 insufficient_credit / version_conflict / turn_in_progress / turn_failed。 */
  code: string;
  /** 面向用户的中文消息（前端可直接展示，也可按 code 覆盖文案）。 */
  message: string;
  /** 是否值得用同一个 action_id 重试。 */
  retryable: boolean;
  /** 建议重试等待毫秒数（例如 turn_in_progress 时）。 */
  retry_after_ms?: number;
  details?: Record<string, unknown>;
}

/**
 * HTTP 非 2xx 响应的 JSON 信封（Content-Type: application/json）。
 * 409 version_conflict / chapter_complete 会附带最新 snapshot，前端可直接对齐界面。
 */
export interface ErrorResponse {
  error: ApiError;
  snapshot?: Snapshot;
}

// ---------------------------------------------------------------------------
// 8. 端点请求/响应形状速查（实现时可直接引用）
// ---------------------------------------------------------------------------

/** GET /api/chapters */
export interface ChapterSummary {
  next?: {
    kind: 'resume' | 'completed' | 'remedial' | 'normal' | 'unavailable';
    targets: string[];
    credit_cost: number;
  };
  chapter_id: string;
  title: string;
  subject: string;
  status: 'available' | 'active' | 'completed' | 'review';
}

export interface ChaptersResponse {
  chapters: ChapterSummary[];
}

/** POST /api/lessons → application/json（纯 JSON，非 SSE）；错误同样为 ErrorResponse JSON。 */
export interface OpenLessonRequest {
  assignment?: { course: string; revision: string; chapter: string; kp: string };
  /** 可选：指定章节（不透明 id；省略时按目录顺序选首章）。 */
  chapter_id?: string;
  remedial?: boolean;
  resume_only?: boolean;
}

/**
 * POST /api/lessons 的 200 JSON 响应。
 * - created:true：新建课次并扣 1 课时（M1a 恒用 single_40min；无 trial 逻辑），snapshot 为 v1、
 *   prompt:null、progress 已 seed；前端随后自动 POST /turn 发送 `start` 动作。
 * - created:false：复用当前 active 课次（不扣费、不新建；过期但未结算的 active 也原样返回）。
 */
export interface OpenLessonResponse {
  lesson_id: string;
  created: boolean;
  snapshot: Snapshot;
}

/** POST /api/lessons/{lesson_id}/turn → text/event-stream；流中事件为 TurnEvent。 */
export interface TurnRequest {
  action: StudentAction;
}

/** GET /api/lessons/{lesson_id}/state → application/json。 */
export type StateResponse = Snapshot;

/** GET /api/me（或 dev-login）→ 当前登录学生身份；用于按学生隔离 localStorage。 */
export interface MeResponse {
  student_id: string;
  display_name: string;
}

/** GET /api/trace?n=50 → 调试用 trace 记录数组（非学生端必需）。 */
export type TraceResponse = Array<Record<string, unknown>>;

// Teacher-only GETs, authorized independently from student sessions.
export interface TeacherRoster {
  students: { id: string; display_name: string }[];
  chapters: { id: string; title: string; subject: string }[];
}

export type ReportStatus = PracticeSupport | 'assisted' | 'review' | 'incorrect' | 'partial'
  | 'pending' | 'untested' | 'explained';

export interface ReportAttempt {
  lesson_id: string;
  question_id: string;
  attempt: number;
  at_ms: number;
  stem: string;
  submitted: string;
  fields?: { label: string; value: string }[];
  support: PracticeSupport | 'review';
  verdict: Verdict;
  awaiting_review?: boolean;
  diagnosis?: {
    category: 'concept' | 'formula' | 'calculation' | 'unit' | 'reading' | 'unknown';
    status: 'candidate' | 'discussed' | 'revised';
    evidence: string;
    source: 'submission' | 'clarification';
  };
}

export interface TeacherReport {
  student_id: string;
  chapter_id: string;
  totals: Partial<Record<ReportStatus, number>>;
  points: {
    id: string;
    title: string;
    explanation_only: boolean;
    explained: boolean;
    status: ReportStatus;
    suggestion: string;
    attempts: ReportAttempt[];
  }[];
}

// ---------------------------------------------------------------------------
// Teacher workbench (audit / students / content library / AI entry).
// Same independent Bearer auth and AIT_REPORT_* authorization as TeacherRoster.
// ---------------------------------------------------------------------------

export interface TeacherStudentSummary {
  id: string;
  display_name: string;
  pending_count: number;
  awaiting_review_count: number;
}

export interface TeacherStudentsResponse {
  students: TeacherStudentSummary[];
  chapters: { id: string; title: string; subject: string }[];
}

export type TeacherReviewStatus =
  | 'approved' | 'pending_review' | 'changes_requested' | 'rejected'
  | 'superseded' | 'draft' | 'validated' | 'evaluated' | 'unknown';

export interface TeacherRuleFinding {
  rule: string;
  detail: string;
}

export interface TeacherReviewInfo {
  status: number;
  status_label: string;
  is_current: boolean;
  item_status: number;
  retired: boolean;
  review_status: TeacherReviewStatus;
  review_status_label: string;
  decision: string | null;
  decision_label: string;
  decided_by: string | null;
  rule_set: string | null;
  checks: Record<string, string>;
  rules_passed: string[];
  exceptions: TeacherRuleFinding[];
  advisories: TeacherRuleFinding[];
  checksum: string | null;
  source_sha256: string | null;
  auto_decision?: string | null;
  auto_decided_by?: string | null;
  teacher_action?: string | null;
  reviewed_by?: number | null;
  reviewed_at?: number | null;
  review_note?: string | null;
}

export interface TeacherReviewHistoryRow {
  id: number;
  item_version_id: number;
  reviewer_id: number;
  reviewer_name: string | null;
  action: 'approve' | 'changes_requested' | 'pending_review';
  action_label: string;
  prev_status: number;
  prev_status_label: string;
  new_status: number;
  new_status_label: string;
  prev_is_current: boolean;
  new_is_current: boolean;
  prev_decision: string | null;
  new_decision: string | null;
  note: string | null;
  request_id: string | null;
  created_at: number;
}

export interface TeacherChapterRef {
  id: string;
  code?: string;
  title: string;
  subject?: string;
  rel_path?: string | null;
  source_available?: boolean;
}

export interface TeacherChapterSummary {
  id: string;
  code: string;
  title: string;
  subject: string;
  rel_path: string | null;
  kp_count: number;
  item_count: number;
  pending_count: number;
  approved_count: number;
  source_available: boolean;
}

export interface TeacherChapterListResponse {
  chapters: TeacherChapterSummary[];
}

export interface TeacherKnowledgePointRef {
  id: string;
  kp_id?: number;
  anchor: string;
  title: string;
  ordinal?: number;
  is_teachable?: boolean;
  assessment_mode?: number;
  mode?: 'evidence' | 'explanation_only';
  min_evidence?: number;
  threshold?: number;
}

export interface TeacherItemSummary {
  id: string;
  item_version_id: number;
  item_id: number;
  code: string;
  kind: 'example' | 'practice';
  purpose: number;
  number: number | null;
  label: string;
  title: string;
  chapter?: TeacherChapterRef;
  knowledge_point?: TeacherKnowledgePointRef;
  stem: string;
  answer_type: number;
  answer_type_name: string;
  gradeable: number;
  status: number;
  is_current: boolean;
  item_status: number;
  retired: boolean;
  review_status: TeacherReviewStatus;
  review_status_label: string;
  decision: string | null;
  decision_label: string;
  decided_by: string | null;
  review_note: string | null;
  reviewed_by: number | null;
  reviewed_at: number | null;
  exceptions: TeacherRuleFinding[];
  advisories: TeacherRuleFinding[];
  rules_passed: string[];
  checks: Record<string, string>;
  rule_set: string | null;
  checksum: string | null;
  media: unknown[];
  source_refs: unknown[];
}

export interface TeacherVisual extends VisualView {
  ordinal: number;
  path: string | null;
  supported: boolean;
}

export interface TeacherBlock {
  id: number;
  code: string | null;
  ordinal: number;
  kind: number;
  kind_name: string;
  text: string;
  tex: string | null;
  payload: Record<string, unknown> | unknown[] | null;
  equation_id: number | null;
}

export interface TeacherEquation {
  id: number;
  code: string | null;
  ordinal: number;
  format: number;
  format_name: string;
  body: string;
  plain: string;
  alt_text: string | null;
  asset_path: string | null;
  text: string;
}

export interface TeacherKnowledgePointContent {
  id: string;
  kp_id: number;
  code: string;
  anchor: string;
  title: string;
  ordinal: number;
  is_teachable: boolean;
  is_required: boolean;
  assessment_mode: number;
  mode: 'evidence' | 'explanation_only';
  threshold: number;
  min_evidence: number;
  blocks: TeacherBlock[];
  equations: TeacherEquation[];
  visuals: TeacherVisual[];
  items: TeacherItemSummary[];
  counts: { examples: number; practices: number; pending: number };
}

export interface TeacherChapterContent {
  id: string;
  code: string;
  title: string;
  subject: string;
  rel_path: string | null;
  source_available: boolean;
  knowledge_points: TeacherKnowledgePointContent[];
}

export interface TeacherMediaCheck {
  ref: unknown;
  path: string | null;
  exists: boolean;
  renderable: boolean;
  error: string | null;
}

export interface TeacherSourceLocator {
  source: string | null;
  anchor: string | null;
  kind: string;
  kind_label: string;
  number: number | null;
}

export interface TeacherItemDetail extends Omit<TeacherItemSummary, 'chapter' | 'knowledge_point'> {
  version: number;
  answer: string | null;
  answer_spec: Record<string, unknown>;
  input_spec: Record<string, unknown>;
  solution_steps: string[];
  explanation: string | null;
  media_checks: TeacherMediaCheck[];
  provenance: Record<string, unknown>;
  source_locator: TeacherSourceLocator;
  source_note: string | null;
  chapter: { id: string; code: string; title: string; subject: string; rel_path: string | null };
  knowledge_point: TeacherKnowledgePointRef & {
    kp_id: number;
    ordinal: number;
    is_teachable: boolean;
    assessment_mode: number;
    mode: 'evidence' | 'explanation_only';
    min_evidence: number;
    threshold: number;
  };
  kp_visuals: TeacherVisual[];
  review: TeacherReviewInfo;
  history: TeacherReviewHistoryRow[];
}

export interface TeacherAuditQueueItem extends TeacherItemSummary {
  history: TeacherReviewHistoryRow[];
  last_review: TeacherReviewHistoryRow | null;
}

export interface TeacherAuditQueue {
  rule_set: string;
  chapter_code: string | null;
  chapters: { id: string; title: string; subject: string }[];
  counts: {
    total: number;
    auto_approved: number;
    teacher_approved: number;
    pending_review: number;
    rejected: number;
    retired: number;
  };
  items: TeacherAuditQueueItem[];
}

export type TeacherReviewAction = 'approve' | 'changes_requested' | 'pending_review';

export interface TeacherReviewRequest {
  action: TeacherReviewAction;
  note?: string;
  expected_status?: number;
  expected_review_id?: number;
  request_id?: string;
}

export interface TeacherReviewResponse {
  replayed: boolean;
  review_id: number | null;
  item: TeacherItemDetail;
  kp?: {
    id: number;
    approved_practices: number;
    assessment_mode: number;
    min_evidence: number;
    threshold: number;
  };
}

export interface TeacherChapterSource {
  chapter: { id: string; title: string };
  path: string;
  bytes: number;
  sha256: string;
  html: string;
}

export interface TeacherItemHistoryResponse {
  item_version_id: number;
  history: TeacherReviewHistoryRow[];
}

/** AI 出题入口（规划中）：仅契约/Mock 骨架，无后端端点、数据库表或模型调用。 */
export interface AiGenerationStep {
  id: string;
  title: string;
  description: string;
}

export interface AiDraftPreview {
  id: string;
  title: string;
  knowledge_point: string;
  kind: string;
  summary: string;
  status: 'planned' | 'draft';
}

export interface AiGenerationPreview {
  stage: 'planned';
  notice: string;
  steps: AiGenerationStep[];
  drafts: AiDraftPreview[];
}
