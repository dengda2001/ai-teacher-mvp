interface ForbiddenScreenProps {
  message: string | null
  onRetry: () => void
  onLogout: () => void
}

export function ForbiddenScreen({ message, onRetry, onLogout }: ForbiddenScreenProps) {
  return (
    <div className="screen">
      <div className="screen-top">
        <div className="wordmark">
          AI Teacher <small>Leaving Cert</small>
        </div>
      </div>
      <div className="screen-card">
        <div className="eyebrow">无法访问</div>
        <h1 className="screen-title">没有权限访问该课次</h1>
        <p className="screen-lead">{message || '请确认你登录的是正确的学生账号。'}</p>
        <div className="screen-actions">
          <button type="button" className="btn primary" onClick={onRetry}>
            重试
          </button>
          <button type="button" className="btn ghost" onClick={onLogout}>
            退出登录
          </button>
        </div>
      </div>
    </div>
  )
}
