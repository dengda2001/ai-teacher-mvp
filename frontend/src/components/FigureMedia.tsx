import type { VisualView } from '../api/contract'

interface Props {
  visual: VisualView
  expanded?: boolean
  onToggle: () => void
}

export function FigureMedia({ visual, expanded = false, onToggle }: Props) {
  const label = expanded ? '缩小图片' : '放大查看'
  const description = visual.description || visual.id
  // The textbook exporter wraps static figures in *_svg.html. Keep controls
  // inside other embedded documents accessible to the student.
  const embedded = visual.kind === 'html'
  const interactive = embedded && !/_svg\.html(?:[?#]|$)/i.test(visual.url)
  return (
    <div className={interactive ? 'figure-media interactive' : 'figure-media'}>
      {embedded ? (
        <iframe src={visual.url} title={description} sandbox="allow-scripts" tabIndex={interactive ? 0 : -1} />
      ) : (
        <img src={visual.url} alt={description} loading={expanded ? 'eager' : 'lazy'} />
      )}
      {(!expanded || !interactive) && (
        <button type="button" className="figure-zoom" aria-label={label} onClick={onToggle}>
          {!expanded && label}
        </button>
      )}
    </div>
  )
}
