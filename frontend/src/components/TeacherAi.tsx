import type { TeacherApi } from '../api/teacherApi'

export function TeacherAi({ api, demo }: { api: TeacherApi; demo: boolean }) {
  const preview = api.getAiPreview()
  return (
    <div className="tw-page">
      <div className="tw-page-head">
        <div>
          <div className="tw-eyebrow">AI 出题 · 规划中</div>
          <h1>AI 出题入口</h1>
          <p className="tw-muted">{preview.notice}</p>
        </div>
        <span className="tw-status" data-review-status="pending_review">仅入口与契约骨架</span>
      </div>

      <section className="tw-plan-notice">
        <strong>本轮范围</strong>
        <p>只保留页面入口、契约类型和模拟数据骨架；不创建生成队列或草案表，不调用模型，也不提供任何写入接口。</p>
      </section>

      <section className="tw-section">
        <h2>规划流程</h2>
        <ol className="tw-plan-steps">
          {preview.steps.map((step, index) => (
            <li key={step.id}>
              <span className="tw-step-index">{index + 1}</span>
              <div>
                <strong>{step.title}</strong>
                <p>{step.description}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="tw-section">
        <div className="tw-section-head">
          <h2>示例草案卡片</h2>
          <span className="tw-muted">以下为 Mock 示例，不会入库、不可审核、不可投放</span>
        </div>
        <div className="tw-draft-grid">
          {preview.drafts.map(draft => (
            <article className="tw-draft-card" key={draft.id}>
              <div className="tw-item-card-head">
                <strong>{draft.title}</strong>
                <span className="tw-status" data-review-status="pending_review">规划中</span>
              </div>
              <p className="tw-muted">知识点 {draft.knowledge_point} · {draft.kind}</p>
              <p>{draft.summary}</p>
              <button type="button" className="btn secondary" disabled>暂未接入生成模型</button>
            </article>
          ))}
        </div>
      </section>

      <section className="tw-section">
        <h2>当前空态</h2>
        <div className="tw-empty">
          <strong>尚未接入生成队列</strong>
          <p>T36–T40 定稿后，将依次接入练习缺口识别、候选题生成、独立解题与自审、题族去重与教师审核、投放与效果验证；在此之前优先使用已审核题库存量。</p>
        </div>
      </section>
      {demo && <p className="tw-footnote">模拟模式 · AI 出题示例卡片为合成数据。</p>}
    </div>
  )
}
