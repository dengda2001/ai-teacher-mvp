# 教师工作台 · 设计

> 待 T10 完成后按 T10 最终状态模型细化；本文件先固化已确认的边界。

## 入口与前端结构

- `frontend/src/main.tsx`：`/teacher` 或 `?teacher=1` 进入 `TeacherWorkbench`（由现有 `TeacherReport` 拆分/扩展）。
- 状态：无需路由库，可用 `?tab=audit|students|content|ai` 或内部 state；默认 `audit`。
- 共享壳：凭据输入 → 验证 `GET /api/teacher/roster` → 工作台导航（审核/学生/内容库/AI 出题）+ 退出（清 token/报告，`pagehide` 清理）。
- 样式：扩展 `teacherReport.css` 为工作台样式（浅色、serif 标题、accent/surface 变量、卡片、指标条、表格/双栏），桌面左侧栏、移动端顶部横向滚动标签；不新增依赖。

## 后端 API（新模块 `api/teacher_workbench.py` 或扩展现有 `api/teacher_report.py`）

全部使用现有 Bearer 校验与 `AIT_REPORT_*` 配置；写操作使用主库连接/事务，审核人 = `AIT_REPORT_TEACHER_ID`（需 role=1 教师）。错误使用统一 JSON 信封，私有 `Cache-Control: no-store`。

- 学生总览：`GET /api/teacher/students`（或扩展现有 roster）→ 授权学生列表 + 每人在可用章节的待判/待复核数量。
- 内容库：
  - `GET /api/teacher/content/chapters` → 已发布章节列表；
  - `GET /api/teacher/content/chapters/{chapter_code}` → 章节下知识点、讲义 blocks（含表格 payload）、formula、visual、按知识点归属的例题/练习摘要与审核状态；
  - `GET /api/teacher/content/items/{item_version_id}` → 教师视图详情（题干、输入规格、答案、评分点/answer_spec、解析步骤、来源定位、媒体依赖、审核状态与历史）。
  - 原教材预览：`GET /api/teacher/content/chapters/{chapter_code}/source` 返回受限的原教材 HTML（只对授权教师；前端用 `iframe sandbox` + `srcDoc`/blob 隔离，不污染主页面；如外部资源不可用则显示说明）。不复用学生端未授权路径。
- 题目审核：
  - `GET /api/teacher/audit/queue?chapter_id=...` → 自动规则标出的例外（复用 T10 规则/报告）；返回原因、规则 id、当前状态和摘要；
  - `POST /api/teacher/audit/items/{item_version_id}/review`：`{action: "approve"|"changes_requested"|"pending_review", note?, expected_status?}`；校验备注（需修改/转待审必填）、乐观锁状态；事务内更新 item_version 审核字段/状态并追加审核历史；按 T10 模型处理 `is_current` 与选题可见性；幂等键可防重复提交；
  - `GET /api/teacher/audit/items/{item_version_id}/history` → 审核历史（或包含在 item 详情中）。
- AI 出题：本轮无后端端点/表；契约与 mock 中预留类型/示例，前端标签展示规划流程与空态。

## 数据与迁移

- 复用 `item_version.status` / `reviewed_by` / `reviewed_at` / `review_note`、`provenance`、`source_refs` 等；与 T10 的状态定义保持一致（自动通过 vs 待审例外）。
- 新增审核历史表（名称待定，如 `content_review`）：`id, tenant_id, item_version_id, reviewer_id, action, prev_status, new_status, note, created_at`，只追加、不覆盖；迁移须安全兼容已有学习库（不重建答案表；遵循现有 schema 升级方式）。
- 写回后，新选题只看当前可用状态；已写入的 `answer`/`kp_progress`/旧版本保持可追溯；旧课次仍可展示历史题目。

## 前端页面要点

- **题目审核**：队列列表（状态角标、原因标签、题号/知识点/题型）→ 详情面板（题干、答案/评分点、来源、图示依赖、规则原因、历史）→ 动作区（通过/需修改/转待审 + 备注），提交后刷新队列/徽标；错误与冲突提示；空态“没有待审例外”。
- **学生**：授权学生极简列表（姓名 + 待复核数）→ 点击进入现有单生报告（可返回工作台）。
- **内容库**：左树（章节→知识点，含计数）右详情；知识点页签：讲义（结构化 blocks/公式/表格/图示）、例题、练习；题目详情教师可见答案/评分点/步骤并可“发起复核”；搜索/筛选。
- **AI 出题**：规划流程步骤说明、空态/示例卡片（mock 数据），明确“暂未接入模型/数据库”。

## 验证

- 后端单测：鉴权/授权、学生总览统计、内容库数据与权限、审核队列、三种动作与备注校验、立即影响新选题而历史不变、追加历史/重审、重复请求/状态冲突、迁移兼容。
- 前端：`npm run lint`、`npm run build`；`?mock=1` 和真实临时库 + Chrome 桌面 1440 / 移动 390 / 320 回放各标签、审核写回与刷新保持。

## 实现落地（2026-12-23）

- **鉴权**：`api/teacher_auth.py` 抽出 T21 Bearer/环境校验，`api/teacher_report.py` 与新 `api/teacher_workbench.py` 共用；`api/app.py` 注册新 router，并为 `/api/teacher/*` 错误响应补 `private, no-store` 头。未授权/无效凭据 401，配置/教师权限/学生范围 403。
- **后端端点**：`GET /api/teacher/students`、`/content/chapters`、`/content/chapters/{code}`、`/content/chapters/{code}/source`、`/content/items/{id}`、`/audit/queue`、`/audit/items/{id}/history`，`POST /audit/items/{id}/review`。读投影在 `infra/sqlite/teacher_workbench.py`；写回在 `app/content_review.py`（单事务 `BEGIN IMMEDIATE`：验证→幂等/乐观锁→更新 `item_version`/provenance→追加 `content_review`→按 `app.seed.kp_modes` 重算受影响 KP）。`/content/items/{id}` 复用 `api.view.input_spec_from_item` 并在读取时补齐 legacy mixed written 评分点（`infra.item_rules.supplement_legacy_item`，不改存储）。
- **迁移**：`db/schema.sql` 新增 `content_review`（21 表 + 1 视图，`user_version` 仍为 2，append-only trigger）；`app/seed.py::ensure_review_schema` 增量 `CREATE TABLE IF NOT EXISTS`，在 `ensure_schema`、`api/service.py` 启动与写事务前都会调用；不重建旧库、不改学习表。`tests/test_schema.py` 表计数同步为 21。
- **前端**：`TeacherWorkbench.tsx` 壳/登录/导航/角标；`TeacherAudit.tsx` 例外队列与详情；`TeacherItemPanel.tsx` 共享教师详情 + 审核表单 + 历史；`TeacherStudents.tsx` + 原 `TeacherReport.tsx` 改为 `TeacherReportView` 保留单生报告；`TeacherContent.tsx`（左树右详情、blocks/表格/公式/图示、例题/练习、教师详情与复核、原教材 `iframe sandbox="" srcDoc` 预览）；`TeacherAi.tsx` 规划入口；`teacherDemo.ts` 提供全标签 Mock 与内存审核模拟；`teacherApi.ts` 封装真实/Mock 请求与 `TeacherApiError`；`contract.ts` 与 `docs/frontend-contract/types.ts` 同步；`teacherReport.css` 扩展响应式工作台样式（≤900px 顶部横向导航、≤560/360px 紧凑布局）。
- **AI 出题**：仅 `AiGenerationStep/AiDraftPreview/AiGenerationPreview` 类型 + `demoAiPreview` Mock + 静态规划页；无后端端点/表/迁移/模型调用/写接口。
- **数据状态**：默认队列 = `item_version.status=3`；通过 `status=4,is_current=1`；需修改/转待审 `status=3,is_current=0`；`content_review` 只追加，`expected_status`/`expected_review_id` 冲突 409 `review_conflict`，`request_id` 重放 200 `replayed=true`（不同请求 409 `idempotency_conflict`）；审核不改 `answer/kp_progress/lesson_session/event/turn_log`，退役 Q5 即使通过也不入新题池。
