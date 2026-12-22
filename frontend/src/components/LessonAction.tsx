import type { ChapterSummary, SummaryPrompt } from '../api/contract'

type Next = ChapterSummary['next'] | SummaryPrompt['next']

export function LessonAction({ next, busy, onOpen }: {
  next: Next
  busy: boolean
  onOpen: (mode?: 'resume' | 'remedial') => void
}) {
  if (!next) return null
  const { kind, targets, credit_cost: cost } = next
  if (kind === 'completed' || kind === 'chapter_complete') return <span>本章已完成</span>
  if (kind === 'unavailable') return <span>暂不可开课</span>
  if (kind === 'remedial' && (!targets?.length || cost == null)) return <span>请返回目录查看补救安排</span>
  const price = cost == null ? '' : `（扣 ${cost} 课时）`
  const label = {
    resume: '继续学习（免费）',
    remedial: `开始补救（扣 ${cost} 课时）`,
    normal: '开始学习' + price,
    next_lesson: ('label' in next ? next.label : '开始下一节') + price,
  }[kind]
  if (!label) return null

  function open() {
    if (kind === 'remedial') {
      if (window.confirm(`补救内容：${targets?.join('、')}。确认开始并扣除 ${cost} 课时？`)) onOpen(kind)
    } else {
      onOpen(kind === 'resume' ? kind : undefined)
    }
  }

  return (
    <button type="button" className="btn primary" data-action={kind} disabled={busy} onClick={open}>
      {label}
    </button>
  )
}
