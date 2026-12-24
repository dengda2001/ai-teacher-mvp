# T48 首次独立验收 · 共性修复后复测记录

- 复测时间：2026-12-24
- 通用修复提交：`c20d4bf`（不针对 T48 写章节代码/提示词/特例；原首验报告 `first-validation-p0.md` 保持冻结不变）
- 配置：与首验相同 manual-plan（`research/first-validation-manual-plan.json`，sha256 `3a7f6d8c…`）、默认 `AIT_PLAN_LANGUAGE=en`、全新临时库、同一 V3 快照与原始样本（sha `f5cf52b0…295a`）
- 结论：**正常导入不再阻塞，复测导入成功；但 P0 完整验收仍未通过（剩余共性/配置缺口见下）。**

## 复测命令与结果

```sh
.venv/bin/python -m app.course_import \
  data/bank-review-v3/review.sqlite \
  /tmp/t48-retest-final/manual-plan.json \
  /tmp/t48-retest-final/course.sqlite
```

- 退出码 0；耗时约 0.41 s（此前首验 `ValueError: 教学节点缺讲义或关联了其他章节`）。
- 新章节为 draft（`chapter.status=0`），未自动发布；coverage targets 8，issues 21。
- `lesson_block`：从 T43.1 来源单元合成 167 条（`source_origin=source-units-fallback`），包含 `kind=0/1/2/3/6/7`，排除 example/question/solution 子树，保留源定位；`knowledge_point` 8 个。
- 计划版本：`plan_version_id=2`、`mode=structured`、`capability=structured`、`plan_key=ac882a34…`、`rules_version=source-units-v1+default-plan-v1+plan-runtime-v1`、`asset_version=4f53cda1…`、`language=en`；来源结构快照 `snapshot_id=2`。
- 题目：15 条候选全部导入为 `item`/`item_version`，均为 `status=3 (pending_review)`、`is_current=0`（无提取规格/技能映射/评分配置，未自动通过；`auto_approved=0`、`pending_review=0` 因均不可用）。
- 来源结构预检：`unknown_embed` ×1（内嵌 `<video>` 仍不可静态使用并标诊断），独立 SVG 2 个已通过 `aria-label` 获得可教学文本并进入默认计划（plan assets=2）；通用例题识别已识别 5 个 example（含 `calc-card` 模板）与内嵌 `quiz-inline` 问题；`worked_example` 表仍为 0。

## P0 仍未通过的缺口（共性，需后续通用解决）

1. 快照 `worked_example=0`，源例题虽能被 T43.1 结构识别，但正常导入流程尚未把源例题转为可分配例题条目，无法核对例题去重/例题路由。
2. 15 条候选仍缺提取规格、技能映射与人工 practice 评分配置，均为待审且不可投放；P0 要求核对题目审核与学习证据，目前只能验证到“不自动发布/不投放”。
3. 内嵌视频仍为不可用资源（已诊断，不静默漏教）；无额外替代说明视频资源未发布。
4. 导入后的课堂开课需在隔离临时库手工启用章节（未自动发布）；本次复测未修改仓库样本或生产数据。

另：同一提交下对 V3 快照其余 47 个章节（排除已在基库的 ch23）逐一执行通用导入，47/47 退出码 0 且生成有效 structured 计划；覆盖物理/化学/数学多套模板。
