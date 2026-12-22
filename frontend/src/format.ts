import type { KpProgressView, PracticeSupport, Prompt, Snapshot, Verdict } from './api/contract'

export interface VerdictMeta {
  label: string
  badge: 'ok' | 'bad' | 'warn' | 'neutral'
  box: 'ok' | 'bad' | 'warn' | 'neutral'
}

export function verdictMeta(verdict: Verdict | string | null | undefined): VerdictMeta {
  switch (verdict) {
    case 'correct':
      return { label: '答对了', badge: 'ok', box: 'ok' }
    case 'incorrect':
      return { label: '还不对', badge: 'bad', box: 'bad' }
    case 'partial':
      return { label: '部分正确 · 按未通过计', badge: 'warn', box: 'warn' }
    case 'needs_judge':
      return { label: '暂时无法自动判定 · 已记录、不计分', badge: 'neutral', box: 'neutral' }
    case 'error':
      return { label: '判分服务暂时不可用 · 已记录、不计分', badge: 'neutral', box: 'neutral' }
    case 'not_graded':
      return { label: '未判分', badge: 'neutral', box: 'neutral' }
    default:
      return { label: String(verdict || '未判分'), badge: 'neutral', box: 'neutral' }
  }
}

export function stageName(stage: string | undefined): string {
  switch (stage) {
    case 'practice':
      return '练习'
    case 'example':
      return '例题'
    case 'review':
      return '复习'
    case 'feedback':
      return '反馈后'
    case 'explain':
      return '讲解'
    default:
      return '课堂'
  }
}

export function followupStageLabel(stage: string | undefined): string {
  switch (stage) {
    case 'practice':
      return '练习中'
    case 'example':
      return '例题中'
    case 'review':
      return '复习中'
    case 'feedback':
      return '反馈后'
    case 'explain':
      return '讲解中'
    default:
      return '课堂'
  }
}

export function kpTitleOf(kps: KpProgressView[] | undefined, id: string | null | undefined): string {
  if (!id) return ''
  const kp = kps?.find((k) => k.id === id)
  return kp ? kp.title : String(id)
}

export function newId(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 8)}`
}

export function currentKpIdFor(snapshot: Snapshot, prompt: Prompt | null): string | null {
  if (prompt && (prompt.kind === 'question' || prompt.kind === 'continue')) {
    if (prompt.kp_id) return prompt.kp_id
  }
  if (snapshot.progress.current_kp_id) return snapshot.progress.current_kp_id
  const current = snapshot.progress.kps.find((k) => k.status === 'current')
  return current ? current.id : null
}

export const supportLabels: Record<PracticeSupport, string> = {
  independent: '首次独立答对',
  hint: '提示后答对',
  question: '提问后答对',
  repeat: '重做答对',
  unknown: '答对，帮助情况未知',
}

export function evidenceLabels(kp: KpProgressView): string[] {
  if (kp.assessment_mode === 'explanation_only') {
    return [kp.status === 'passed' ? '已讲解' : '本段为讲解内容']
  }
  const labels = (Object.keys(supportLabels) as PracticeSupport[]).flatMap(kind => {
    const count = kp.correct_by_support?.[kind]
    return count ? [supportLabels[kind] + ' ' + count + ' 次'] : []
  })
  return labels.length ? labels : [kp.evidence_n ? '已有作答，继续练习' : '还没有作答记录']
}
