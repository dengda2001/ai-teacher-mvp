import type { MultiPartPartSpec, Prompt, QuestionPrompt, StudentInput } from '../api/contract'

const CHECK_STEP_DRAFT_MAX_CHARS = 1000

function numericDraft(spec: Extract<QuestionPrompt['input'], { kind: 'numeric' }>, values: Record<string, string>): string {
  const pieces: string[] = []
  for (const field of spec.fields ?? []) {
    const value = String(values[field.key] ?? '').trim()
    if (!value) continue
    const unit = field.unit ? ` ${field.unit}` : ''
    pieces.push(`${field.label || field.key}=${value}${unit}`)
  }
  for (const written of spec.written ?? []) {
    const value = String(values[written.key] ?? '').trim()
    if (value) pieces.push(`${written.label || written.key}：${value}`)
  }
  return pieces.join('；')
}

function partDraft(part: MultiPartPartSpec, draft: Record<string, string>): string {
  if (part.input.kind === 'choice') {
    return part.input.options.filter(o => draft[o.id]).map(o => o.label).join('、')
  }
  if (part.input.kind === 'numeric') {
    return numericDraft(part.input, draft)
  }
  if (part.input.kind === 'short_text') {
    return String(draft.text ?? '').trim()
  }
  return ''
}

/**
 * 由当前题目 prompt 与已填草稿 compose 一句给老师检查单步的简短描述。
 * 全部为空时返回 undefined（服务端使用通用第一步检查文本）。
 */
export function buildCheckStepDraft(prompt: QuestionPrompt, values: Record<string, string>): string | undefined {
  const spec = prompt.input
  if (!spec) return undefined
  let summary = ''
  if (spec.kind === 'numeric') {
    summary = numericDraft(spec, values)
  } else if (spec.kind === 'short_text') {
    summary = String(values.text ?? '').trim()
  } else if (spec.kind === 'multi_part') {
    const pieces: string[] = []
    for (const part of spec.parts) {
      const piece = partDraft(part, partValues(part, values))
      if (piece) pieces.push(`${part.label}：${piece}`)
    }
    summary = pieces.join('；')
  }
  if (!summary) return undefined
  return Array.from(`我目前填写：${summary}`).slice(0, CHECK_STEP_DRAFT_MAX_CHARS).join('')
}

export function partKey(id: string, key: string) {
  return JSON.stringify([id, key])
}

export function partValues({ id, input }: MultiPartPartSpec, values: Record<string, string>) {
  const keys = input.kind === 'numeric' ? input.fields.map(f => f.key)
    : input.kind === 'choice' ? input.options.map(o => o.id) : ['text']
  return Object.fromEntries(keys.map(key => [key, values[partKey(id, key)] ?? '']))
}

export function buildStudentInput(prompt: Prompt, values: Record<string, string>): StudentInput | null {
  if (prompt.kind !== 'question') return null
  const spec = prompt.input
  if (!spec) return null
  if (spec.kind === 'multi_part') {
    const parts: Record<string, StudentInput> = Object.create(null)
    for (const part of spec.parts) {
      const draft = partValues(part, values)
      if (!Object.values(draft).some(value => value.trim())) continue
      if (part.input.kind === 'choice') {
        const selected = part.input.options.map(o => o.id).filter(id => draft[id])
        if (!part.input.multiple && selected.length !== 1) return null
        parts[part.id] = { kind: 'choice', selected }
      } else {
        const answer = buildStudentInput({ ...prompt, input: part.input }, draft)
        if (!answer) return null
        parts[part.id] = answer
      }
    }
    return Object.keys(parts).length ? { kind: 'multi_part', parts } : null
  }
  if (spec.kind === 'numeric') {
    const fields = spec.fields ?? []
    if (fields.length === 0) return null
    const incomplete = fields.some((f) => !String(values[f.key] ?? '').trim())
    if (incomplete) return null
    const out: Record<string, string> = {}
    for (const f of [...fields, ...(spec.written ?? [])]) out[f.key] = String(values[f.key] ?? '')
    return { kind: 'numeric', values: out }
  }
  if (spec.kind === 'short_text') {
    const text = String(values.text ?? '')
    if (!text.trim()) return null
    return { kind: 'short_text', text }
  }
  return null
}
