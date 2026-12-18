import type { ToastMessage } from '../state/lessonReducer'

interface ToastProps {
  toast: ToastMessage | null
}

export function Toast({ toast }: ToastProps) {
  return (
    <div className={`toast ${toast ? 'show' : ''}`} role="status" aria-live="polite">
      {toast ? toast.message : ''}
    </div>
  )
}
