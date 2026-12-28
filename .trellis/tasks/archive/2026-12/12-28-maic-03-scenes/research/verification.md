# MAIC-03 验证记录

## 命令与结果

```bash
# 定向场景生成/校验测试
.venv/bin/python -m unittest -v tests.test_openmaic_scenes
# Ran 5 tests in 0.641s — OK

# 后端全量单元测试（临时 DB，不访问网络，不读写 data/）
.venv/bin/python -m unittest discover -s tests
# Ran 555 tests in 62.460s — OK

# 上游 @openmaic/dsl 校验（de331b9，2026-12-28 经用户允许在 /tmp/maic01 执行）
MAIC_ROOT=/tmp/maic01 node .trellis/tasks/archive/2026-12/12-28-maic-03-scenes/research/validate_scenes.mjs /tmp/maic03_plans.json
# validated_scenes 12 validated_actions 98 errors 0
```

> 本次上游 DSL 校验从物理 heat 2 段 + 数学 circles 10 段生成 12 个原生场景、98 个动作，`validateScene` / `validateAction` 全部通过（0 errors）。证据脚本：`research/validate_scenes.mjs`；生成中间文件 `/tmp/maic03_plans.json` 为当次临时证据。

> 2026-12-28 本机执行结果；全量中的 `ResourceWarning` 为既有测试提示。未修改前端文件，未运行前端 lint/build。

## 覆盖与证据

| 验收点 | 证据 |
| --- | --- |
| T43 固定版本 → 物理/数学同一 KPInput 契约生成，无 Demo ID | `tests/fixtures/openmaic_scenes/physics_heat.annotations.json`（真实 `ch23.html#heat`，2 段）与 `maths_circles.annotations.json`（真实 `3. length_area_volume.html#circles`，10 段）；`test_physics_and_maths_generate_validated_plans_from_same_contract`、`test_t43_fixtures_match_real_plan_segments` |
| 每段来源/意图/变量约束/验证关系/预测→操作→反馈证据；目标缺失阻断 | `KPInput`/`SegmentPlan` 契约见 `docs/openmaic-scene-contract.md`；`test_input_validation_localizes_segment_errors`、`test_validator_blocks_wrong_actions_and_reveal_order` |
| slide 先动作后讲、短 laser、5s 清除；interactive 仅四类 widget、隐藏目标先 reveal | `validate_scene_plan` 与 `test_validator_blocks_wrong_actions_and_reveal_order`；`playback_policy` 常量断言 |
| 生成/播放/切页/暂停恢复自动检查 | 生成结构/动作/目标/关系/策略 + `validate_playback_sequence` / `resume_from_breakpoint`（动作级断点不重放、换页清除）；`test_physics_and_maths_generate_validated_plans_from_same_contract` |
| 失败定位到 segment 并回退上一 validated 版本；原版不被修改 | `test_failure_falls_back_to_previous_validated_revision`；输入/上一版本快照保持不变断言 |
| 幂等/确定性 | 同输入同 revision 输出完全一致；revision 2 生成新 `idempotency_key`/`scene_id`/`scene_version` |

## 未验证与边界

- **上游 JS 校验已通过**：经用户允许，在 `/tmp/maic01` 运行 `@openmaic/dsl` `validateScene`/`validateAction`，12 个生成场景、98 个动作 0 errors；Python 校验器仍镜像同一结构规则用于日常单测。
- **Runtime 导入/导出回归与真实渲染/播放/切页/暂停恢复页面检查未执行**：本任务只做计划层纯状态自动检查与上游 DSL 结构校验；实际 Runtime 导入/导出、页面、桌面/移动/触摸由 MAIC-04/09 按各自任务实跑证据补齐，未标记为通过。
- **未接入上游 generation/renderer**：`app/openmaic_scenes.py` 产出原生 `Scene`/`Action` 结构供后续导入/发布；未调用模型/Provider/工作台生成。
- 未实现 MAIC-08 的队列/审核/发布存储；本轮只提供幂等键、revision 与回退输入。

## implement.md 清单状态

- [x] 读取 maic-02 契约、T43 固定版本和原版模板；锁定 de331b9 与 5s/原生 widget 规则 → `docs/openmaic-scene-contract.md`。
- [x] 定义 KPInput、SegmentPlan、错误码、版本和幂等键；补充物理/数学 fixture，禁止 Demo ID → `app/openmaic_scenes.py`、两个 annotations fixture。
- [x] 实现预检：来源、目标、变量、约束、关系、预测/操作/反馈覆盖；输出可审核报告 → `validate_kp_input`、`generate_scene_plans` 的 `plans/rejected/fallbacks`。
- [x] 生成原生 slide/interactive 结构并校验四类 widget action 及 reveal 顺序 → 见“未验证与边界”：未调用上游 generation/renderer/JS validator，结构规则镜像实现。
- [x] 播放策略/切页/暂停恢复的自动检查 → `playback_policy`、`validate_playback_sequence`、`resume_from_breakpoint`；真实 Runtime 适配留在 MAIC-04。
- [x] 运行 schema/目标/关系/幂等/双课生成测试，失败保留证据并回退 → 上述测试；导出回归未执行（见边界）。
- [ ] 交给 maic-09 做页面与两真实课程验收 → 已写入 `docs/openmaic-scene-contract.md` 第 6 节与 `docs/openmaic-pilot.md` 交接边界，实跑由 MAIC-09/Luna 执行。
