export interface Visual {
  id: string
  kind: string
  desc: string
  url: string
}

export interface OutlineNode {
  seq: number
  kp_id: string
  anchor: string
  title: string
  threshold: number
  status: string
  level: number
}

export interface Summary {
  nodes?: Record<string, number>
  mastery_avg?: number
  mastery_nodes?: number
  questions?: number
  correct?: number
}

export interface AppState {
  sid: string
  student_id: string
  phase: string
  kp_id: string | null
  seq: number | null
  level: number
  threshold: number | null
  outline: OutlineNode[]
}

export interface SessionResp {
  sid: string
  student_id: string
  course_id: string
}

export type Block =
  | { type: 'eyebrow'; text: string }
  | { type: 'heading'; text: string }
  | { type: 'p'; text: string }
  | { type: 'note'; text: string }
  | { type: 'list'; ordered?: boolean; items: string[] }
  | { type: 'equation'; items: string[] }
  | { type: 'table'; caption: string; headers: string[]; rows: string[][] }

/**
 * 服务端 action。契约见 design.md §3。
 * 用「可选字段的单接口」而非严格 discriminated union，
 * 以兼容服务端未来新增的次要字段，同时保持渲染简单。
 */
export interface Action {
  type: string
  // node_enter / explain
  kp?: string
  title?: string
  seq?: number
  threshold?: number
  has_questions?: boolean
  text?: string
  formulas?: number
  next_examples?: number
  next_questions?: number
  // example / question
  example_id?: string
  q_id?: string
  question?: string
  kind?: string
  index?: number
  total?: number
  hints?: string[]
  // solution
  solution?: string
  steps?: string
  skipped?: boolean
  has_more?: boolean
  remaining?: number
  // feedback / needs_judge
  correct?: boolean
  detail?: string
  feedback?: string
  level?: number
  outcome?: string
  answer?: string
  submitted?: string
  note?: string
  // node_passed / done / error
  reason?: string
  summary?: Summary
  message?: string
  // graphics
  visuals?: Visual[]
  blocks?: Block[]
  next?: Action
}

export interface StepEvent {
  type: string
  answer?: string
}
