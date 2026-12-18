import type { ApiError, MeResponse } from '../api/contract'

interface LoadingScreenProps {
  bootError: ApiError | null
  me: MeResponse | null
  onRetry: () => void
  onLogout: () => void
}

export function LoadingScreen({ bootError, me, onRetry, onLogout }: LoadingScreenProps) {
  return (
    <div className="screen">
      <div className="screen-top">
        <div className="wordmark">
          AI Teacher <small>Leaving Cert</small>
        </div>
        {me ? (
          <div className="screen-user">
            <button type="button" className="btn ghost" onClick={onLogout}>
              退出登录
            </button>
          </div>
        ) : null}
      </div>
      <div className="screen-card screen-card-center" role="status" aria-live="polite">
        <div className="eyebrow">AI Teacher</div>
        <h1 className="screen-title">正在准备你的课堂…</h1>
        {bootError ? (
          <>
            <div className="error-banner" role="alert">
              <div className="error-text">
                <b>加载失败</b>
                {bootError.message}
              </div>
            </div>
            <div className="screen-actions">
              <button type="button" className="btn primary" onClick={onRetry}>
                重试
              </button>
              <button type="button" className="btn ghost" onClick={onLogout}>
                退出登录
              </button>
            </div>
          </>
        ) : (
          <p className="screen-lead">正在恢复上次的课次与学习进度，请稍候。</p>
        )}
      </div>
    </div>
  )
}
