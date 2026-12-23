# 教师工作台（题目审核、学生、内容库、AI 出题入口）

P1 · 前置任务 [T10 题目与讲义导入契约](../12-21-teach-t10/prd.md)（自动通过 + 例外队列与审核状态模型）· 复用 [T21 单生学情报告](../archive/2026-12/12-21-teach-t21/prd.md)、[T08 待判/待复核](../archive/2026-12/12-21-teach-t08/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md)

## 目标

扩展现有 `/teacher` 单页为教师工作台，供教师查看和处理题目审核例外、学生情况、所有知识点/试题/教材，并为后续 AI 出题预留入口。学生端不改动。

## 已确认决策（grilling 结果）

- **入口**：沿用 `/teacher`（及 `/?teacher=1`）单 SPA，保留现有 `Authorization: Bearer` 凭据登录（`AIT_REPORT_TOKEN` / `AIT_REPORT_TEACHER_ID` / `AIT_REPORT_STUDENT_IDS`）与 `?mock=1` 模拟模式；审核人记为 `AIT_REPORT_TEACHER_ID`；不做多教师账号/角色。
- **导航**：默认打开「题目审核」（带例外数量角标）→「学生」→「内容库」→「AI 出题（规划中）」。桌面左侧导航，移动端顶部标签。
- **数据来源**：只读主 SQLite 的已发布章节（当前 ch23：9 个可教点 + 8 例题 + 14 练习 + 教材 blocks/公式/图示）；不接入本地未入库的 V3 审核快照；其他章节后续入库自动出现。
- **审核对象**：主库 item_version 级的练习题与例题；知识点/讲义不设审核状态。
- **审核队列**：默认只显示自动校验标出的例外队列；内容库中任何题（包括自动通过）都可发起复核/改判。
- **审核动作与生效**：
  - `通过`：备注可选，item_version 标为核准；
  - `需修改` / `转待审`：必须填写原因，该题不再进入新学生选题；
  - 动作立即影响新选题；历史作答、旧版本、已打开课次不受影响；
  - 每次动作追加审核历史（审核人、时间、前后状态、备注），可再次审核改判，最新一条决定当前状态。
- **学生**：极简学生列表（已授权学生姓名 + 待复核/待判数量），点击进入现有单生学情报告；不做班级统计、不改判（T22 范围）。
- **内容库**：单一标签，左侧章节/知识点树，右侧按知识点展示教材讲义 blocks（文本/列表/表格）、公式、图示（结构化安全渲染）、例题与练习题（教师可见答案、评分点、解析步骤、审核状态）；顶部搜索/筛选；提供沙箱化的原教材预览入口（不将原脚本混入主页面）。
- **AI 出题**：只做入口 + 契约/Mock 骨架（展示未来流程与空态/示例），不建数据库表、不写迁移、不调用模型；T36–T40 定稿后另接真实实现。
- **视觉**：沿用 `teacherReport.css` 浅色克制风格与 CSS 变量，扩展为工作台布局，不引入 UI 库或新依赖；桌面/移动端可用（1440 / 390 / 320 宽度）。

## 验收

- [x] 题目审核：例外队列显示自动规则原因、原题/答案/评分点/来源/审核历史；通过/需修改/转待审写回主库并追加历史；需修改/转待审后不再进入新选题、历史作答与旧版本不变；重复提交/并发状态变更不覆盖。
- [x] 学生：仅授权学生可见，列表显示待复核数量并可进入现有单生报告；未授权返回 401/403。
- [x] 内容库：章节/知识点树、讲义/公式/图示/表格安全渲染、例题/练习详情与教师答案/评分点、来源定位、原教材沙箱预览。
- [x] AI 出题：入口与契约/Mock 骨架可用，无数据库写入、无模型调用。
- [x] 响应式（桌面/手机）、`?mock=1` 与真实临时库回放、后端单测与前端 lint/build 通过；记录复现条件、结果与未验证项。

## 依赖说明

- **依赖（已落代码）**：T10 的自动通过 + 例外队列和审核状态模型已在 `71f4535` 落地（check 通过；教师例外审核验收项仍待在教师工作台中完成）。本任务复用其状态/规则，不再重复实现。
- **复用（已完成）**：T21 单生报告页面与 `/api/teacher/roster`、`/api/teacher/students/{id}/report`；T08 的待判/待复核数据。
- **不依赖**：T11（教师核准题组）、T22（学生作答改判）、T24（班级薄弱点）、T36–T40（AI 出题实现）。这些后续可以在此工作台上扩展。

## 2026-12-23 实现与验证

- **实现**：
  - 后端：`api/teacher_auth.py`（共享 `AIT_REPORT_*` Bearer 校验）、`api/teacher_workbench.py`（学生总览、内容库/详情/原教材源、审核队列/写回/历史，全部 `private, no-store` 错误信封）、`infra/sqlite/teacher_workbench.py`（只读投影；复用 `input_spec_from_item`/legacy written 补充）、`app/content_review.py`（单事务 `BEGIN IMMEDIATE` 写回：乐观锁/幂等、`item_version` + provenance、追加历史、按 `kp_modes` 重算受影响 KP 阈值）、`app/seed.py`（`ensure_review_schema` 增量迁移、`kp_modes` 公开）、`api/service.py` 启动补表、`api/app.py` 注册路由与 teacher 错误头、`api/teacher_report.py` 复用鉴权；`db/schema.sql` 新增 `content_review`（21 表 + 1 视图，`user_version` 仍为 2，append-only trigger）。
  - 前端：`TeacherWorkbench` 壳/登录/导航/角标；`TeacherAudit` 例外队列与详情；`TeacherItemPanel` 共享教师详情 + 审核表单 + 历史；`TeacherStudents` + `TeacherReportView`（保留原单生报告）；`TeacherContent`（左树右详情、blocks/表格/公式/图示、例题/练习、详情复核、`iframe sandbox="" srcDoc` 原教材预览）；`TeacherAi` 规划占位；`teacherApi.ts` 真实/Mock 客户端；`teacherDemo.ts` 全标签 Mock 与内存审核模拟；`contract.ts` 与 `docs/frontend-contract/types.ts` 同步；`teacherReport.css` 工作台响应式样式（≤900/560/360px）。
  - 文档：`docs/contracts.md` §5.2、`docs/frontend-api.md` 教师工作台端点与 AI 规划说明、`docs/question-bank.md`、`docs/ai-question-generation.md`、`README.md`；任务 `design.md`/`implement.md`。
- **复现条件**：临时 SQLite（`/tmp/tw_ui.sqlite`，`seed_ch23` 后插入一条待判/一条错答），不触碰 `data/ch23_legacy.sqlite`、`.idea/`、其他任务；后端 `api.server --port 8200 --no-auto-seed --components dev`，环境变量 `AIT_REPORT_TOKEN`/`AIT_REPORT_TEACHER_ID=1`/`AIT_REPORT_STUDENT_IDS=2`；前端 Vite dev（临时 config 代理 8200）；不调用付费模型。
- **结果**：
  - 后端单测：`.venv/bin/python -m unittest discover -s tests` → **484 tests OK**（新增 `tests/test_teacher_workbench.py` 8 项；`tests/test_schema.py` 更新为 21 表 + 1 视图）。覆盖鉴权/授权（401/403、学生 Cookie 无效、非 active 管理员、草稿章节/题目）、学生总览统计（已授权与已发布章节限定、待判与待复核）、内容库结构与权限（10 KP/59 blocks/7 公式/4 图示/22 题、Q12/Q1/Q6 详情、原教材 SHA-256、草稿排除）、例外队列 8 题与规则原因/计数、approve/changes_requested/pending_review 校验与备注必填、通过/移出即时影响新选题与阈值（home 2/0.75；energy explanation_only→1→2）、历史追加与重审、示例复核、退役 Q5 不入选、`answer/kp_progress/lesson_session/event/turn_log` 不变、`request_id` 重放与冲突、`expected_status/expected_review_id` 409、并发双写仅一胜、`content_review` 迁移补表不重建且 append-only trigger。
  - 离线 eval：`.venv/bin/python -m app.eval` → **total=33 passed=33 failed=0 assertions=418**。
  - 前端：`cd frontend && npm run lint` 通过（仅保留既有 `markdown.tsx` Fast Refresh 警告及 `TeacherAudit/TeacherContent` 4 条 `set-state-in-effect` 提示，0 error）；`npm run build` 通过（`tsc -b` + vite build，65 modules）。
  - 浏览器（Playwright 1.66.1 + 本机 Chromium 1255 headless，视口 1440/390/320）：`?mock=1` 与真实临时库均通过。验证：默认题目审核与角标、Q12 备注必填/需修改/通过移出队列及角标变化、真实库刷新重登录后保持（Q12 已通过且 home 阈值变为 2/0.75）、内容库 10 KP（热/家庭/灯丝/水等）、表格/公式/图示渲染、Q1 教师答案/字段/容差/步骤、Q12 审核历史、原教材 `iframe sandbox=""` 预览（脚本被阻止且未注入主页面）、学生总览与单生报告往返、AI 出题占位无可用写按钮；全部标签在 1440/390/320 无横向溢出；仅出现浏览器对沙箱 iframe 阻止脚本执行的预期日志。
- **复核补充（check，2026-12-23）**：
  - 本任务相关单测 `.venv/bin/python -m unittest tests.test_teacher_workbench tests.test_schema tests.test_teacher_report` → 全通过（`test_teacher_workbench` 由 8 项增为 10 项，补测“旧 current 版本替代为 status=6”与“原教材路径越界/空路径拒绝”）。
  - 复核时发现 2 项由上一提交 `14ef4ea` 薄分段合并引起的失败（`test_explain_rephrase_maps_to_followup_and_keeps_state`、`test_kill_resume_drill_with_real_subprocess`）；主会话已在 `1685557` 调整“末尾短段并入前段”的体积保护并修复。修复后全量 `.venv/bin/python -m unittest discover -s tests` → **488 tests OK**。
  - 离线 eval 复核：`total=33 passed=33 failed=0 assertions=418`；前端 `npm run lint`（0 error，仅既有 warning）与 `npm run build` 通过。
  - 复核修复：`TeacherContent` 原教材/章节请求竞态（切换章节时中止在途请求并关闭预览弹窗）；`TeacherAudit` 切换章节筛选时重置详情加载态；Mock 幂等重放返回原始 `review_id`。
- **未验证/未决**：
  - 未在实体手机/真实教师试用中走查，仅 Chromium 视口模拟；未做人工视觉像素评审。
  - 未改动 `data/ch23_legacy.sqlite`（其真实历史数据迁移沿用 T10 副本验证，本任务用临时库与 `ensure_schema` 旧库模拟覆盖）；未在真实生产库执行任何教师审核结论，Q5/Q12/Q14/Q16/Q19–Q22 的内容决定仍待教师。
  - 未接入真实 AI 出题/模型（按范围仅入口与契约/Mock 骨架）；未做多教师账号或学生作答改判（T22 范围）。
