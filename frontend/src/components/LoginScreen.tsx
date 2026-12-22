import type { ApiError } from '../api/contract'

interface LoginScreenProps {
  authBusy: boolean
  loginError: ApiError | null
  onLogin: () => void
}

export function LoginScreen({ authBusy, loginError, onLogin }: LoginScreenProps) {
  return (
    <div className="screen">
      <div className="screen-top">
        <div className="wordmark">
          AI Teacher <small>Leaving Cert</small>
        </div>
      </div>
      <div className="screen-card">
        <div className="eyebrow">学生端 · Leaving Cert</div>
        <h1 className="screen-title">开始你的课堂</h1>
        <p className="screen-lead">
          每节课 40 分钟，老师会按知识点分段讲解、出例题和练习，并根据你的作答给出反馈。
          请先登录学生账号。
        </p>
        {loginError ? (
          <div className="error-banner" role="alert">
            <div className="error-text">
              <b>登录失败</b>
              {loginError.message}
            </div>
          </div>
        ) : null}
        <div className="screen-actions">
          <button
            type="button"
            className="btn primary screen-primary"
            onClick={onLogin}
            disabled={authBusy}
          >
            {authBusy ? '正在登录…' : '开发登录'}
          </button>
        </div>
        <p className="screen-note">
          开发环境使用演示学生账号登录（HttpOnly 会话 Cookie）；登录后可继续上次的课次。
        </p>
      </div>
    </div>
  )
}
