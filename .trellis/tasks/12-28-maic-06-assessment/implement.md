# MAIC-06 执行计划

1. [x] 盘点 LangGraph 判题、提示、gate、证据和幂等契约，定义 OpenMAIC 事件映射。
2. [x] 为正式题、临时题、例题建立隔离的输入/呈现/记录 fixture。
3. [x] 接入四级提示、帮助程度、换题独立验证和 pending_review。
4. [x] 回放正常、提示、重复提交、刷新、断线、超时和判不了场景；Luna 页面检查未执行（见 research/verification.md）。
5. [x] 保留原课堂回退，记录 verdict/route/证据差异；未通过不得宣称掌握。

## 完成记录（2026-12-28）

- 模块：`app/openmaic_assessment.py`（`classify_question_source/mastery_policy/evidence_policy`、四级 `next_hint_request`、`build_submission_audit`、`pending_review_record/resolve_pending_review`、`feedback_presentation`、`presentation_event_effect`）。
- Fixture：`tests/fixtures/openmaic_assessment/{hint-levels,question-isolation,pending-review}.json`。
- 文档/规范：`docs/openmaic-assessment.md`、`.trellis/spec/backend/openmaic-assessment.md`；测试：`tests/test_openmaic_assessment.py`；证据：`research/verification.md`。
- 测试：定向 5 项通过；全量 unittest 570 项通过。
- 边界：未改既有判题/提示节点；真实 OpenMAIC 页面输入/提示/反馈渲染与 Luna 页面/桌面移动检查未执行，未宣称通过。
