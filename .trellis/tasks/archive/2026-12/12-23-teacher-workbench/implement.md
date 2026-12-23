# 教师工作台 · 执行清单

前置：等待 T10 完成、check 通过并归档后再 `task.py start` 本任务。

1. **对齐 T10**：阅读 T10 最终 PRD/design/实现（自动通过规则、例外队列来源、item_version 审核状态、seed 行为），确定例外队列的取数方式，避免重复实现规则。
2. **后端**
   - 审核历史表 + 兼容迁移；审核写回服务（事务、乐观状态校验、备注规则、幂等、立即影响新选题）。
   - 教师 API：学生总览、内容库/题目详情/原教材来源、审核队列/详情/提交/历史；沿用现有 Bearer 鉴权与授权名单。
   - 单测覆盖鉴权、统计、队列、写回/生效/历史/冲突、迁移兼容。
3. **前端**
   - 将 `/teacher` 拆为工作台壳 + 现有单生报告视图；导航顺序：题目审核（默认，例外角标）→ 学生 → 内容库 → AI 出题。
   - 题目审核队列/详情/动作与反馈；学生极简列表 + 进入报告；内容库左树右详情（讲义/公式/图示/表格、例题/练习、答案/评分点、来源、原教材沙箱预览）；AI 出题骨架页。
   - 扩展 `teacherReport.css` 为响应式工作台样式；mock 数据与新增契约类型（保持 `docs/frontend-contract/types.ts` 与 `frontend/src/api/contract.ts` 同步）。
4. **验证**
   - `.venv/bin/python -m unittest discover -s tests`
   - `.venv/bin/python -m app.eval`
   - `cd frontend && npm run lint && npm run build`
   - 临时库 + Chrome 桌面 1440 / 390 / 320 回放全部标签与审核写回、刷新保持、权限拒绝。
   - 在 `prd.md` 追加验证记录，不勾未验证项，不提交/归档（主会话负责）。

## 完成记录

- 后端：`app/content_review.py`、`infra/sqlite/teacher_workbench.py`、`api/teacher_workbench.py`、`api/teacher_auth.py`、`app/seed.py`、`api/service.py`、`api/app.py`、`api/teacher_report.py`、`db/schema.sql`；新增 `tests/test_teacher_workbench.py`，更新 `tests/test_schema.py`。
- 前端：`TeacherWorkbench.tsx`、`TeacherAudit.tsx`、`TeacherItemPanel.tsx`、`TeacherStudents.tsx`、`TeacherReport.tsx`、`TeacherContent.tsx`、`TeacherAi.tsx`、`TeacherText.tsx`、`TeacherVisuals.tsx`、`teacherLabels.ts`、`teacherReport.css`、`teacherApi.ts`、`teacherDemo.ts`、`main.tsx`、`contract.ts`。
- 验证结果与未验证项见 `prd.md`「2026-12-23 实现与验证」；未提交、未归档。
