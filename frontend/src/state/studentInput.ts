import type { MultiPartPartSpec, Prompt, StudentInput } from '../api/contract'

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
