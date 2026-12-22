import type { Prompt, Snapshot } from '../api/contract'
import { currentKpIdFor } from '../format'

interface MobileProgressProps {
  snapshot: Snapshot
  prompt: Prompt | null
  railOpen: boolean
  onToggle: () => void
}

export function MobileProgress({ snapshot, prompt, railOpen, onToggle }: MobileProgressProps) {
  const kps = snapshot.progress.kps
  const targetId = currentKpIdFor(snapshot, prompt)
  const cur =
    kps.find((k) => k.id === targetId) ??
    kps.find((k) => k.status === 'current') ??
    kps[0] ??
    null
  const done = kps.filter((k) => k.status === 'passed').length
  const label =
    snapshot.progress.chapter_complete && !snapshot.progress.current_kp_id && snapshot.progress.kps.every((k) => k.status === 'passed')
      ? '本章已完成'
      : cur
        ? `KP ${cur.ordinal} · ${cur.title}`
        : '本章已完成'

  return (
    <div className="mobile-progress">
      <button
        type="button"
        className="mp-toggle"
        onClick={onToggle}
        aria-expanded={railOpen}
        aria-controls="kp-rail"
      >
        进度
      </button>
      <div className="mp-text">
        <b>{label}</b>
        <span>
          已完成 {done}/{kps.length}
          {cur?.assessment_mode === 'explanation_only' ? ' · 讲解' :
            cur?.correct_by_support?.independent ? ' · 独立答对 ' + cur.correct_by_support.independent + ' 次' : ''}
        </span>
      </div>
    </div>
  )
}
