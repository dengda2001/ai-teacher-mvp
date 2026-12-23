import { useRef, useState } from 'react'
import type { TeacherVisual, VisualView } from '../api/contract'
import { FigureMedia } from './FigureMedia'

function toVisual(visual: TeacherVisual): VisualView {
  return {
    id: visual.id,
    kind: visual.kind,
    url: visual.url,
    description: visual.description || visual.id,
  }
}

export function TeacherVisualGallery({ visuals }: { visuals: TeacherVisual[] }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [zoom, setZoom] = useState<VisualView | null>(null)
  if (!visuals.length) return null

  function openFigure(visual: TeacherVisual) {
    setZoom(toVisual(visual))
    dialogRef.current?.showModal()
  }

  return (
    <>
      <div className="tw-visual-grid">
        {visuals.map(visual => (
          <figure className="tw-visual-card" key={visual.id}>
            {visual.supported === false ? (
              <p className="tw-muted">暂不支持预览该图示类型（{visual.kind}）。</p>
            ) : (
              <FigureMedia visual={toVisual(visual)} onToggle={() => openFigure(visual)} />
            )}
            <figcaption>
              <b>{visual.id}</b>
              {visual.description || '（无图注）'}
            </figcaption>
          </figure>
        ))}
      </div>
      <dialog
        className="figure-dialog"
        ref={dialogRef}
        aria-label="图示放大"
        onClose={() => setZoom(null)}
      >
        <button type="button" className="btn secondary" onClick={() => dialogRef.current?.close()}>关闭</button>
        {zoom && <FigureMedia visual={zoom} expanded onToggle={() => dialogRef.current?.close()} />}
      </dialog>
    </>
  )
}
