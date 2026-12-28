# OpenMAIC 标准场景契约（MAIC-03）

> 规划/实现日期：2026-12-28。上游固定快照 `de331b9`（`@openmaic/dsl` 0.14.1）；上游能力与限制见 [openmaic-capabilities.md](openmaic-capabilities.md)，桥接字段/版本见 [openmaic-bridge-contract.md](openmaic-bridge-contract.md)。实现与测试：`app/openmaic_scenes.py`、`tests/test_openmaic_scenes.py`、`tests/fixtures/openmaic_scenes/`。

## 1. 边界

- 本层只做 KP/segment → OpenMAIC 原生场景的**纯规划、生成与校验**：不访问网络、不调用模型、不写数据库、不改原版课堂。
- 输入来自 T43 固定版本计划（`source-plan-v1` / `default-plan-v1`）和真实教材来源；`legacy_limited` 或无固定计划不得生成。
- 输出 `SegmentPlan` 是版本化、可审核、可回退的计划；`scene` 字段使用 OpenMAIC 原生 `Scene` 结构（`id/stageId/title/order/type/content/actions`），后续由 MAIC-04/08 接入 Runtime 导入/审核/发布。
- 不使用任何课程专属 Demo ID。`scene_id`、`stage_id`、`canvas/element/action` ID 都从来源 sha256、契约版本、target、segment、revision 确定性派生。

## 2. KPInput

由 `build_kp_input_from_t43_plan(plan, structure, target, annotations)` 从真实 T43 计划构建；同一契约覆盖物理与数学。

| 字段 | 说明 |
| --- | --- |
| `schema` | 固定 `openmaic-scenes/1` |
| `source{path,sha256}` | 教材来源与内容摘要 |
| `t43_plan{schema,rules_version}` | 输入固定计划版本（`source-plan-v1` / `default-plan-v1`） |
| `target` / `kp_id` / `title` | KP 标识与标题 |
| `segments[]` | 与 T43 `target.segments` 一一对应，顺序保持 |

`segments[]` 字段：

- `segment_id`、`order`、`title`、`intent`（来自 `display_intent`）、`text`（主单元原文）、`sourceRefs[]`（教材 locator + path + sha256，可选 `assets[]` 原图引用）。
- `sceneType`：`slide` 或 `interactive`；普通讲解不得强行添加 `interactive`/滑块。
- `relations[]`：至少一条可验证关系；每条含 `id`、`inputs[]`、`output`、`rule`、`observable`、`check`，`id` 唯一。
- `predictionPrompt{prompt,expected}`：预测/目标；`feedbackRule`：预测后的反馈规则。二者所有 segment 必填。
- `interactive`（仅 `sceneType=="interactive"`）：`widgetType`（`simulation|diagram|code|game|visualization3d|procedural-skill`）、自包含 `html`、可选 `widgetConfig{type,...}`、`variables[]`（`name/min/max/step/default/unit`，范围合法且 default 在范围内）、`constraints[]`（`id/rule/description`，至少一条）、`targets[]`（选择器必须真实存在于 `html`）、`hiddenTargets[]`（必须是 `targets` 子集）、可选 `actions[]`（缺省时按变量默认值自动生成互动动作）。

物理 fixture：`tests/fixtures/openmaic_scenes/physics_heat.annotations.json`（T43 `heat` 2 段）；数学 fixture：`tests/fixtures/openmaic_scenes/maths_circles.annotations.json`（T43 `circles` 10 段）。

## 3. SegmentPlan

| 字段 | 说明 |
| --- | --- |
| `schema` / `rules_version` / `upstream_snapshot` | `openmaic-scenes/1`、`openmaic-scenes-rules/1`、`de331b9d...` |
| `idempotency_key` | `{source.sha256}:openmaic-scenes/1:{target}:{segment_id}:{revision}`（同 08 的 sourceHash+contractVersion+scope+revision） |
| `revision` / `scene_version` | 生成 revision；`scene_version` 记录生成场景版本（对应导入后的场景版本绑定） |
| `target` / `kp_id` / `segment_id` / `segment_index` / `segment_total` | 定位到 KP/segment |
| `title` / `intent` / `scene_type` / `status` | `status ∈ draft|validated|rejected` |
| `scene` | 原生 `Scene`：`type:"slide"` 时有 `content.canvas{id,theme,elements[],background,viewportSize,viewportRatio}`；`type:"interactive"` 时有 `content{type,html,url,widgetType,widgetConfig?}`；动作在 `scene.actions[]` |
| `evidence` | `sourceRefs`、`relations`、`prediction`、`action`（slide: `slide_walkthrough` + 目标/动作数；interactive: `interactive_experiment` + widgetType/targets/hiddenTargets/variables/constraints）、`feedback{rule}` |
| `playback_policy` | `effect_auto_clear_ms:5000`、`clear_on_scene_change:true`、`widget_state_buffer_ms:300`、`resume_at_action_boundary:true` |

ID 规则示例：`stage_id = "stage_" + sha256(source.sha256:openmaic-scenes/1:target)[:16]`；`scene_id = "scene_" + sha256(plan_key)[:16]`；动作 `act_NN_<sha8>`、文本元素 `text_<role>_<sha8>`。

## 4. 动作与时序规则

**slide**：

- 允许原生 slide 动作（`spotlight/laser/speech/wb_*/play_video/discussion`），禁止 `widget_*`。
- `spotlight`/`laser` 的 `elementId` 必须存在于 `canvas.elements[]`。
- 先动作后讲：每个 `spotlight`/`laser` 后必须紧跟 `speech`。
- `laser` 只做短强调：其后 `speech.text` 长度 ≤ 120 字符，且不允许连续两个 `laser`。
- `playback_policy` 固定 5s 自动清除、换页清除、动作级恢复；不能用固定 5s 作为讲解定位算法。

**interactive**：

- 仅允许 `speech` 与四类 widget action：`widget_highlight`、`widget_setState`、`widget_annotation`、`widget_reveal`；其他动作（如 `spotlight`/`laser`）拒绝。
- `target` 必须属于 `evidence.action.targets` 且真实存在于 `html`（`#id`、`.class`、`[attr="value"]`）。
- 隐藏目标（`hiddenTargets`）在 `widget_highlight`/`widget_annotation` 前必须已有同目标 `widget_reveal`。
- `widget_setState.state` 的键必须是已声明变量，数值必须在变量 `[min,max]` 内。
- 校验镜像上游 `@openmaic/dsl` `validate.ts` 的 `ACTION_REQUIRED_FIELDS` 与 `Scene`/`InteractiveContent` 结构（de331b9）。

## 5. 错误码与回退

诊断结构：`{code, path, message, segment_id?}`；输入错误定位到 `segment_id` 后阻断该 segment，不发布未验证场景。

| code | 触发 |
| --- | --- |
| `INPUT_SCHEMA_INVALID` | schema/根字段/场景类型非法 |
| `SOURCE_MISSING` | 缺来源或 `sourceRefs`（path/sha256） |
| `SEGMENT_EMPTY` | 缺 segment 标题/意图/原文 |
| `RELATION_INVALID` | 缺关系或关系字段不完整/重复 id |
| `PREDICTION_INVALID` / `FEEDBACK_INVALID` | 缺预测/反馈规则 |
| `UNEXPECTED_INTERACTIVE` | 普通 slide 段携带 interactive/变量/约束 |
| `INTERACTIVE_SPEC_INVALID` | widgetType/widgetConfig/html 非法 |
| `VARIABLE_INVALID` / `CONSTRAINT_INVALID` | 变量范围/默认值非法或约束缺失 |
| `WIDGET_TARGET_MISSING` | 目标选择器不在 html/targets 中，或 hiddenTarget 未声明 |
| `WIDGET_ACTION_NOT_ALLOWED` / `WIDGET_REVEAL_ORDER` / `WIDGET_STATE_INVALID` | 互动动作越权、隐藏目标先于 reveal、状态非法 |
| `SLIDE_ACTION_NOT_ALLOWED` / `SLIDE_TARGET_MISSING` / `SLIDE_ACTION_ORDER` / `SLIDE_LASER_TOO_LONG` | slide 动作类型/目标/先动作后讲/短 laser 违规 |
| `SCENE_DSL_INVALID` | 原生 Scene/Action 结构或 playback_policy/证据非法 |
| `VERSION_MISMATCH` | rules_version / upstream_snapshot / scene_version 失配 |
| `SCENE_GENERATION_FAILED` | 生成异常（定位到 segment） |

**回退**：`generate_scene_plans(kp_input, revision=n, previous=[...])` 对失败 segment 返回诊断与 `rejected[]`；若 `previous` 有同 segment 的 `validated` 计划，则回退该版本进入 `plans` 并在 `fallbacks[]` 记录 `from_revision` 与诊断码；没有上一版本时该 segment 不进入 `plans`。生成过程不修改 `kp_input` 或 `previous`，原版课堂/Demo 不被触碰。

## 6. 幂等与自动检查

- `generate_scene_plans` 对同一输入与 `revision` 输出完全确定、可重复；新 revision 生成新 `idempotency_key`/`scene_id`/`scene_version`。
- `validate_playback_sequence(plans)` 检查场景顺序严格递增、跨场景动作 ID 唯一、`playback_policy` 常量、每个动作边界的断点可恢复且不重放已播动作、换页清除策略。
- `resume_from_breakpoint(plan, action_index)` 返回从断点动作开始的剩余动作；越界抛 `ValueError`。
- 上游 `@openmaic/dsl` 已对物理/数学生成的 12 个场景、98 个动作执行 `validateScene`/`validateAction` 校验（0 errors）；页面级桌面/移动/触摸、真实 Runtime 播放渲染与导出回归不在本任务宣称通过，留待 MAIC-04/09 实跑证据。

## 7. 验证命令

```bash
.venv/bin/python -m unittest -v tests.test_openmaic_scenes
.venv/bin/python -m unittest discover -s tests
```
