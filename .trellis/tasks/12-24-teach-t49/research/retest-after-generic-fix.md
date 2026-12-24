# T49 首次独立验收 · 共性修复后复测记录

- 复测时间：2026-12-24
- 通用修复提交：`c20d4bf`（不针对 T49 写章节代码/提示词/特例；原首验报告 `first-validation-p0.md` 保持冻结不变）
- 配置：与首验相同 manual-plan（`research/first-validation-manual-plan.json`，sha256 `0c898d01…`）、默认 `AIT_PLAN_LANGUAGE=en`、全新临时库、同一 V3 快照与原始样本（sha `1c25e4d5…c241`）
- 结论：**正常导入不再阻塞，复测导入成功；但 P0 完整验收仍未通过（剩余缺口见下）。**

## 复测命令与结果

```sh
.venv/bin/python -m app.course_import \
  data/bank-review-v3/review.sqlite \
  /tmp/t49-retest-final/manual-plan.json \
  /tmp/t49-retest-final/course.sqlite
```

- 退出码 0；耗时约 0.45 s（此前首验 `ValueError: 教学节点缺讲义或关联了其他章节`）。
- 新章节为 draft（`chapter.status=0`），未自动发布；coverage targets 12，issues 75。
- `lesson_block`：从 T43.1 来源单元合成 216 条（`source_origin=source-units-fallback`），保留结构/源定位，排除 example/question/solution 子树；`knowledge_point` 12 个。
- 计划版本：`plan_version_id=2`、`mode=structured`、`capability=structured`、`plan_key=756f1e3e…`、`rules_version=source-units-v1+default-plan-v1+plan-runtime-v1`、`asset_version=4f53cda1…`、`language=en`；来源结构快照 `snapshot_id=2`。
- 题目：19 条候选全部导入为待审 `item`/`item_version`（`status=3, is_current=0`；无技能映射/评分规格，未自动通过；`auto_approved=0`、`pending_review=0` 因均不可用），`worked_example` 仍为 0。
- 来源结构预检：43 个 figure 含图注/`aria-label`，`dynamic_resource` ×4（4 个交互 canvas 不静态执行）；通用例题识别已识别 7 个 worked example（`article.card` + `teaching-label` / 标题模板）并区分 student 题干与 teacher `worked-steps` 解答；默认计划 assets 28、valid=true。
- 跨章链接 `real_numbers.html` 仍只作为跨章链接记录，未当作本章插图。

## P0 仍未通过的缺口（共性，需后续通用解决）

1. 快照 `worked_example=0`（源有 7 个 worked example 结构），正常导入流程尚未将源例题转为可分配例题条目，无法完成例题去重/题解路由首验。
2. 19 条候选仍无技能映射、提取规格及人工 practice 评分配置，无法投放；P0 题目审核/学习证据仅验证到“待审不投放”。
3. 4 个交互 canvas（立体/展开图/组装等）为动态资源，已标诊断但仍需教师确认替代素材/待审；54 个 visuals 未安装到课堂视觉表（coverage 记录 `missing_visual`）。
4. 图文对照/尺寸标注/设问闭合的课堂级抽查仍需在隔离临时库完成发布前人工配置后再验。

另：同一提交下对 V3 快照其余 47 个章节（排除已在基库的 ch23）逐一执行通用导入，47/47 退出码 0 且生成有效 structured 计划。
