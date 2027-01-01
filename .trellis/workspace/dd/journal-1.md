# Journal - dd (Part 1)

> AI development session journal
> Started: 2026-12-02

---



## Session 1: 多章教学与评分收尾、扩题规划
<!-- trellis-session: v=2 fp=6a7f193fbb385060 -->

**Date**: 2026-12-22
**Task**: 多章教学与评分收尾、扩题规划
**Branch**: `feat/m1a-data-llm`

### Summary

提交题库、评分和多章教学成果，归档 13 个已验收任务。AI 自主出题 T36–T40 排到最后，仅规划。

### Git Commits

| Hash | Message |
|------|---------|
| `923044c` | feat: complete teaching question bank and diagnosis |
| `1c26d74` | docs: defer AI question generation and independent review to T36–T40 |

### Testing

- [OK] 开发阶段 405 项后端测试、33 项评估与前端构建通过。收尾已检查文档链接和任务状态。

### Status

[OK] **Completed**

### Next Steps

- 先做 T03–T05 续课和补救，保留 T10、T11、T12 的未验收项。


## Session 2: 完成 T03–T05 续课与补救收尾
<!-- trellis-session: v=2 fp=d381c0a27d20b9e8 -->

**Date**: 2026-12-22
**Task**: 完成 T03–T05 续课与补救收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成续课资格、补救知识点恢复与补救入口；413 单测、33 个离线场景、前端 lint/build、Chrome mock 通过；Ruff 缺失。

### Main Changes

- 统一续课与补救开课资格，支持多目标新轮次、余额不足与失败回滚。
- 更新前端动作入口、mock transport、API 合约与任务文档。

### Git Commits

| Hash | Message |
|------|---------|
| `5ed6f47` | feat: unify lesson resume and remedial entry |

### Testing

- [OK] 413 项 unittest 通过。
- [OK] app.eval：33/33 场景通过。
- [OK] frontend lint/build 与 Chrome mock 通过；Ruff 未安装。

### Status

[OK] **Completed**

### Next Steps

- T06


## Session 3: T06 完成提交与归档
<!-- trellis-session: v=2 fp=cf6585c234eb8f51 -->

**Date**: 2026-12-22
**Task**: T06 完成提交与归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T06 本地提交、测试验收与 Trellis 归档。

### Main Changes

- 完成章节总结 UI、3/9 累计进度与响应式布局。
- 归档任务并修正 T06 相关相对链接。

### Git Commits

| Hash | Message |
|------|---------|
| `aa31fd9` | feat: add chapter summary flow and lesson completion UI |

### Testing

- [OK] 414 个 unittest 全部通过。
- [OK] app.eval：33/33 通过，100%。
- [OK] frontend lint/build 通过；Chrome 1440/390/320 宽度检查通过。

### Status

[OK] **Completed**

### Next Steps

- 继续 T12。


## Session 4: T12 完成提交与归档
<!-- trellis-session: v=2 fp=780a8879c8446582 -->

**Date**: 2026-12-22
**Task**: T12 完成提交与归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T12 掌握证据分层实现、验证与 Trellis 归档。

### Main Changes

- 区分讲解型知识点与可考核知识点，展示提示后、提问后、重做及帮助未知证据。
- 归档任务并修正 T12 相关相对链接。

### Git Commits

| Hash | Message |
|------|---------|
| `99a49e9` | feat: separate taught and mastered knowledge progress |

### Testing

- [OK] 416 个 unittest 全部通过。
- [OK] app.eval：33/33 通过，100%。
- [OK] frontend lint/build、git diff --check 通过；Chrome 1440/390/320 进度面板检查通过。

### Status

[OK] **Completed**

### Next Steps

- 第二步 T15，等待 T11 题库就绪。


## Session 5: T16 学生节奏与反馈完成并修复讲解格式
<!-- trellis-session: v=2 fp=fcb1e4e4ae71a6ce -->

**Date**: 2026-12-22
**Task**: T16 学生节奏与反馈完成并修复讲解格式
**Branch**: `feat/m1a-data-llm`

### Summary

实现讲解/作答辅助动作、反馈已会内容与下一步；修复讲解公式渲染并收紧讲解提示词；T16 归档。

### Main Changes

- 讲解后提供换种讲法/我想自己试，练习与例题提供检查一步；rephrase/check_step 映射为追问，explain skip 直达例题或练习。
- 反馈增加已知已会内容与下一步建议；契约、mock、fixture、文档同步。
- 前端兜底渲染 LaTeX 公式；提示词要求贴近教材 blocks、每段约 80–180 字且禁止 LaTeX。

### Git Commits

| Hash | Message |
|------|---------|
| `0d22556` | feat: add staged pacing aids and student-readable feedback |
| `9450f39` | fix: render math in explanations and tighten lesson prompts |

### Testing

- [OK] 426 项后端 unittest 通过；离线 eval 33/33 通过。
- [OK] 前端 lint/build 通过；mock 下 1440/390/320 宽度回放通过。

### Status

[OK] **Completed**

### Next Steps

- T15 等待 T11 教师核准题库；T07、T21 可并行开工。


## Session 6: T16.1–3 自动讲解节奏提交归档
<!-- trellis-session: v=2 fp=8f589a9a200f644d -->

**Date**: 2026-12-23
**Task**: T16.1–3 自动讲解节奏提交归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成自动分段讲解、暂停恢复、速度偏好与打断保护，并完成本地归档。

### Main Changes

- 仅提交 T16.1–3 指定前端、文档和任务路径，未触及 T07 并行改动。

### Git Commits

| Hash | Message |
|------|---------|
| `3651541` | feat: add automatic explanation pacing |

### Testing

- [OK] 前端 lint/build 通过；保留 markdown.tsx Fast Refresh warning。
- [OK] Chrome pace-final：手动模式刷新记忆、历史上翻暂停、后台暂停和速度选择通过。

### Status

[OK] **Completed**

### Next Steps

- 继续后续任务。


## Session 7: T07 保存待判答案完成并归档
<!-- trellis-session: v=2 fp=39721279649e667b -->

**Date**: 2026-12-23
**Task**: T07 保存待判答案完成并归档
**Branch**: `feat/m1a-data-llm`

### Summary

复用 answer 行定义待判记录与幂等保存，修复末题判分超时导致的知识点死路；T07 归档。

### Main Changes

- 待判记录（practice + needs_judge/error）沿用确定性 submission_id；grade 重放复用首判，不重复调用 grader。
- decide 遇待判不误导放弃/重讲，practice 可重新找回待判题；补充契约与单测。

### Git Commits

| Hash | Message |
|------|---------|
| `8b5c470` | feat: persist pending practice answers without penalizing students |

### Testing

- [OK] 443 项后端 unittest 通过；离线 eval 33/33 通过。

### Status

[OK] **Completed**

### Next Steps

- 开始 T08 恢复判分与结果同步（注意重判后按 item_version_id 去重证据）。


## Session 8: T16.4 讲解节奏与图示修正提交归档
<!-- trellis-session: v=2 fp=03ed4b414d6223ea -->

**Date**: 2026-12-23
**Task**: T16.4 讲解节奏与图示修正提交归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T16.4 自动讲解打断恢复、图示坐标修正与重讲体验修正。

### Main Changes

- 仅提交 T16.4 指定路径，未触及并行 T08 改动。

### Git Commits

| Hash | Message |
|------|---------|
| `f10689d` | feat: polish explanation pacing and figure assets |

### Testing

- [OK] 前端 lint/build、444 个 unittest、33 项评测和 diff check 通过。
- [OK] Chrome 验证 Figure 23.2 坐标、放大暂停、滚动恢复、重讲自动/手动暂停行为。

### Status

[OK] **Completed**

### Next Steps

- 继续后续任务。


## Session 9: T08 提交与归档
<!-- trellis-session: v=2 fp=968402f112606b60 -->

**Date**: 2026-12-23
**Task**: T08 提交与归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T08 恢复判分与结果同步实现、验证及归档。

### Main Changes

- 仅提交 T08 指定路径，保留题库开发与并行工作树改动。

### Git Commits

| Hash | Message |
|------|---------|
| `4cc43ed` | feat: add T08 teaching continuity and seed support |

### Testing

- [OK] 455 个 unittest 全部通过。
- [OK] app.eval 33/33；前端 lint/build 通过；success/review 两个 mock 场景通过。

### Status

[OK] **Completed**

### Next Steps

- 继续后续任务。


## Session 10: 教材媒体核对与 V4 预览验证
<!-- trellis-session: v=2 fp=4df1c223e0c69a24 -->

**Date**: 2026-12-23
**Task**: 教材媒体核对与 V4 预览验证
**Branch**: `feat/m1a-data-llm`

### Summary

完成教材媒体审计、最终 V4 预览生成与 390px Chrome 批量检查。

### Main Changes

- 新增题库媒体审计与 review 导出，保留原页查看链接并标记动画待核。

### Git Commits

| Hash | Message |
|------|---------|
| `afa0fd6` | feat: add textbook media audit and review export |

### Testing

- [OK] 459 项全量测试通过；题库专测 12 项通过。
- [OK] 48 章、639 张预览全部解码成功，0 横向溢出；Ch23 电路图完整，原页链接存在。

### Status

[OK] **Completed**

### Next Steps

- 动画与交互教材原页尚未逐一验证。


## Session 11: T21 单生学情报告提交归档
<!-- trellis-session: v=2 fp=7ab868928f1424f6 -->

**Date**: 2026-12-23
**Task**: T21 单生学情报告提交归档
**Branch**: `feat/m1a-data-llm`

### Summary

完成单生学情报告、管理员默认关闭演示流与 T21 归档。

### Main Changes

- 提供报告统计、知识点原答与脱敏日志展示，保留教师试用入口为管理员显式开启。

### Git Commits

| Hash | Message |
|------|---------|
| `6f5319f` | feat: add teacher report and admin-safe demo flow |

### Testing

- [OK] 464 个 unittest、33 项评测通过；前端 lint/build 与 Chrome 1440/390/320 smoke 通过。

### Status

[OK] **Completed**

### Next Steps

- 后续需真实教师试用；当前未进行。


## Session 12: 教师工作台与 T10 自动通过、讲解分段修复
<!-- trellis-session: v=2 fp=afa0633aae8ec4d7 -->

**Date**: 2026-12-23
**Task**: 教师工作台与 T10 自动通过、讲解分段修复
**Branch**: `feat/m1a-data-llm`

### Summary

T10 自动通过+例外队列、教师工作台（审核/学生/内容库/AI占位）、讲解分段与提示词修复；T10 待教师审核例外后归档。

### Main Changes

- T10 自动通过与例外队列；教师工作台审核写回、学生总览、内容库与原教材沙箱预览。
- 讲解分段合并薄段、图随所属段；禁止编造题干；修复 followup token 预算。

### Git Commits

| Hash | Message |
|------|---------|
| `71f4535` | feat: auto-approve textbook imports and queue review exceptions |
| `14ef4ea` | fix: merge thin explanation segments and stop inventing example numbers |
| `1685557` | fix: keep large lead segments from swallowing short trailing segments |
| `8eea22b` | feat: add teacher workbench for review, students, content, and AI stub |
| `41bd4b5` | docs: record T11 question bank gap audit |

### Testing

- [OK] 488 项 unittest 通过；离线 eval 33/33；前端 lint/build 与浏览器回放通过。

### Status

[OK] **Completed**

### Next Steps

- 在 /teacher 审核 ch23 的 8 道例外题后归档 T10；下一步 T22 或 T26。


## Session 13: 完成 T41 讲解完整性与降级收尾
<!-- trellis-session: v=2 fp=2819494a79bccd2b -->

**Date**: 2026-12-24
**Task**: 完成 T41 讲解完整性与降级收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T41 实现、测试、提交与 Trellis 归档；修正 backlog 和父任务实施计划链接。

### Main Changes

- 提交 T41 代码、测试、文档并归档任务。

### Git Commits

| Hash | Message |
|------|---------|
| `2a45e20` | feat: complete T41 explanation integrity and fallback |
| `3d35e3d` | chore: archive completed T41 task |

### Testing

- [OK] 已由开发方回报全量 494、后续 66、20 测试，eval 33，前端 2，build，lint 5 旧警告，PC1366。

### Status

[OK] **Completed**

### Next Steps

- 继续 T42。


## Session 14: 完成 T42 教材覆盖与学习证据收尾
<!-- trellis-session: v=2 fp=8a45f2df29b655a8 -->

**Date**: 2026-12-24
**Task**: 完成 T42 教材覆盖与学习证据收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T42 教材覆盖与学习证据实现、测试、提交与 Trellis 归档；修正 backlog 和父任务实施计划链接。

### Main Changes

- 提交 T42 实现、测试、文档并归档任务。

### Git Commits

| Hash | Message |
|------|---------|
| `5ebaffa` | feat: add T42 course coverage and evidence reporting |
| `7db8a58` | chore: archive completed T42 task |

### Testing

- [OK] 已由开发方回报全量 497、eval 33、最终定向 15、前端 build、lint 5 旧警告、PC 检查通过。

### Status

[OK] **Completed**

### Next Steps

- 继续 T43。


## Session 15: 完成 T43.1 教材结构保留与来源定位收尾
<!-- trellis-session: v=2 fp=2f13d813ca0f1f94 -->

**Date**: 2026-12-24
**Task**: 完成 T43.1 教材结构保留与来源定位收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T43.1 来源单元解析、诊断、旧路径对照、最小夹具与归档；更新交接指向 T43.2。

### Main Changes

- 新增 app/source_units.py 与 docs/source-structure.md，交付来源单元、原文对照表、兼容读取与诊断。
- 新增 tests/fixtures/t43 无外部依赖夹具及 tests/test_source_units.py。
- 提交 T43.1 实现并归档任务，修正 backlog 与父任务交接链接。

### Git Commits

| Hash | Message |
|------|---------|
| `fe5ab66` | feat: preserve textbook source structure and locators |
| `696dbb6` | chore: archive completed T43.1 task |

### Testing

- [OK] 定向 test_source_units 12 项通过；全量 unittest 509 项通过；离线 eval 33 项通过（无真实模型调用）。本地 V3 快照对照用例执行通过，未跳过；未改前端。

### Status

[OK] **Completed**

### Next Steps

- 继续 T43.2 按教材结构生成默认教学计划。


## Session 16: 完成 T43.2 默认教学计划与结构校验收尾
<!-- trellis-session: v=2 fp=7f2de416c6f2a263 -->

**Date**: 2026-12-24
**Task**: 完成 T43.2 默认教学计划与结构校验收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T43.2 零模型默认计划、校验器、可读差异、夹具与归档；交接指向 T43.3。

### Main Changes

- 新增 app/lesson_plan.py 与 docs/lesson-plan.md，按原文边界分组并校验覆盖、顺序、图示与题解边界。
- 新增 T43.2 夹具及 plan/check JSON，补充 tests/test_lesson_plan.py。
- 提交实现并归档任务，修正 backlog 与父任务交接链接。

### Git Commits

| Hash | Message |
|------|---------|
| `cf6a1a1` | feat: build deterministic default lesson plans from textbook structure |
| `b431a6b` | chore: archive completed T43.2 task |

### Testing

- [OK] 定向 test_lesson_plan 20 项通过；全量 unittest 529 项通过；离线 eval 33 项通过（无真实模型调用）；未改前端。

### Status

[OK] **Completed**

### Next Steps

- 继续 T43.3 教学图接入与计划版本复用。


## Session 17: 完成 T43.3 教学图接入与计划版本复用收尾
<!-- trellis-session: v=2 fp=95dfd76a76f259c6 -->

**Date**: 2026-12-24
**Task**: 完成 T43.3 教学图接入与计划版本复用收尾
**Branch**: `feat/m1a-data-llm`

### Summary

完成 T43.3 版本化计划存储复用、会话固定版本、运行时裁剪、回退兼容与撤审题保护；更新首验交接。

### Main Changes

- 新增 app/plan_store.py、infra/sqlite/plan_store.py、runtime/teaching/plan_runtime.py，增量迁移共享快照与计划版本表。
- 接入 prepare/explain_plan/视图与服务开课，未公开题解不进入计划；撤审题在选题前重新校验。
- 新增 docs/plan-reuse.md、T48/T49 首验运行说明及 tests/test_plan_reuse.py；归档 T43.3。

### Git Commits

| Hash | Message |
|------|---------|
| `0f3cd87` | feat: wire versioned lesson plans into teaching graph |
| `886853d` | chore: archive completed T43.3 task |

### Testing

- [OK] 定向 test_plan_reuse 11 项通过；全量 unittest 540 项通过；离线 eval 33 项通过；可靠性演练 3 项 PASS；前端 lint（5 旧 warning）与 build 通过；无真实模型调用。

### Status

[OK] **Completed**

### Next Steps

- 按交接在同一实现提交上依次完成 T48、T49 首验并冻结报告。


## Session 18: MAIC-01 Runtime baseline closeout
<!-- trellis-session: v=2 fp=4beb9bfaa74d40ca -->

**Date**: 2026-12-28
**Task**: MAIC-01 Runtime baseline closeout
**Branch**: `docs/openmaic-integration-plan`

### Summary

Completed MAIC-01 OpenMAIC runtime baseline documentation, SDK/API and page evidence checks, archived task, and preserved unrelated dirty files.

### Git Commits

| Hash | Message |
|------|---------|
| `d53bf0c` | docs: record MAIC-01 runtime baseline |

### Status

[OK] **Completed**


## Session 19: MAIC-02 教学桥接契约完成
<!-- trellis-session: v=2 fp=f84b805d4fd60698 -->

**Date**: 2026-12-28
**Task**: MAIC-02 教学桥接契约完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成 MAIC-02 教学桥接契约、fixture 与可执行验证，归档任务。

### Main Changes

- 新增 docs/openmaic-bridge-contract.md 与 docs/openmaic-bridge-contract/fixtures/（5 类命令、13 类事件、回执、正式提交映射、21 例拒绝矩阵）。
- 新增 tests/test_openmaic_bridge_contract.py 与 research 盘点/完整流/错误恢复/验证记录。
- 新增 .trellis/spec/backend/openmaic-bridge-contract.md 并接入 spec index 与 docs/openmaic-integration.md。

### Git Commits

| Hash | Message |
|------|---------|
| `c2d2bf9` | docs: define OpenMAIC bridge contract |

### Testing

- [OK] 定向 test_openmaic_bridge_contract 5 项通过；全量 unittest 550 项通过；未改前端，未运行前端检查。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-03 标准教案与场景生成，按桥接契约字段与 fixture 实现绑定/校验。


## Session 20: MAIC-03 标准场景生成与校验完成
<!-- trellis-session: v=2 fp=1bbbaf6a965df387 -->

**Date**: 2026-12-28
**Task**: MAIC-03 标准场景生成与校验完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成 MAIC-03 KPInput/SegmentPlan 契约、物理/数学 fixture、场景生成与校验、回退/幂等/恢复检查，归档任务。

### Main Changes

- 新增 app/openmaic_scenes.py 与 tests/test_openmaic_scenes.py、tests/fixtures/openmaic_scenes/。
- 新增 docs/openmaic-scene-contract.md 与 .trellis/spec/backend/openmaic-scene-contract.md，并接入 spec index/融合文档。

### Git Commits

| Hash | Message |
|------|---------|
| `6599dea` | feat: generate OpenMAIC standard scenes from fixed lesson plans |

### Testing

- [OK] 定向 test_openmaic_scenes 5 项通过；全量 unittest 555 项通过；未改前端。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-04 原生课堂入口与播放；上游 JS 校验/导出/真实 Runtime 渲染留给 04/09 实跑。


## Session 21: MAIC-04 原生课堂网关完成
<!-- trellis-session: v=2 fp=1cc5fe9d19a2ec9e -->

**Date**: 2026-12-28
**Task**: MAIC-04 原生课堂网关完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成 MAIC-04 课堂网关：桥接命令/事件校验路由、必答 gate、旁路/求助/正式提交分流与恢复，归档任务。

### Main Changes

- 新增 app/openmaic_bridge.py（桥接校验参考实现）与 app/openmaic_classroom.py（ClassroomController/derive_gate/map_formal_submit）。
- 新增 tests/test_openmaic_classroom.py、docs/openmaic-classroom.md 与 .trellis/spec/backend/openmaic-classroom.md。

### Git Commits

| Hash | Message |
|------|---------|
| `ed840ab` | feat: add OpenMAIC classroom gateway with gate and recovery routing |

### Testing

- [OK] 定向课堂+桥接测试 7 项通过；全量 unittest 557 项通过；未改前端，未运行浏览器页面检查。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-05 语音契约与回退；真实浏览器/Runtime 端到端页面与桌面/移动验收留待 MAIC-09 实跑。


## Session 22: MAIC-05 语音契约与回退完成
<!-- trellis-session: v=2 fp=6f23244d0e5da1d7 -->

**Date**: 2026-12-28
**Task**: MAIC-05 语音契约与回退完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成 MAIC-05 语音网关：TTS/ASR 请求字段、metadata/录音限制、独立开关、取消/切段/迟到丢弃、audio-ended 幂等与回退；真 key 实网验收未执行。

### Main Changes

- 新增 app/openmaic_voice.py、tests/test_openmaic_voice.py 与 tests/fixtures/openmaic_voice/。
- 更新 docs/openmaic-voice-contract.md 第 4 节并新增 .trellis/spec/backend/openmaic-voice.md。

### Git Commits

| Hash | Message |
|------|---------|
| `42dde14` | feat: add OpenMAIC voice gateway with fallback and late-response guards |

### Testing

- [OK] 定向 test_openmaic_voice 8 项通过；全量 unittest 565 项通过；未使用真实 provider/密钥、未改前端。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-06 正式判题与提示；真 key TTS/ASR 与桌面手机语音页面检查留待集成环境。


## Session 23: MAIC-06 正式判题与提示完成
<!-- trellis-session: v=2 fp=4871eb44ff2136b6 -->

**Date**: 2026-12-28
**Task**: MAIC-06 正式判题与提示完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成 MAIC-06 判题/提示审计适配：题目类别隔离、固定四级提示、帮助程度/换题证据、pending_review 与 regrade 恢复、呈现 gate 不放行。

### Main Changes

- 新增 app/openmaic_assessment.py、tests/test_openmaic_assessment.py 与 tests/fixtures/openmaic_assessment/。
- 新增 docs/openmaic-assessment.md 与 .trellis/spec/backend/openmaic-assessment.md 并接入文档/spec 索引。

### Git Commits

| Hash | Message |
|------|---------|
| `ba3c9c9` | feat: add OpenMAIC assessment audit with fixed hints and pending review |

### Testing

- [OK] 定向 test_openmaic_assessment 5 项通过；全量 unittest 570 项通过；未改前端、未运行 Luna 页面检查。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-07 补救与回看；真实页面渲染与教师复核页面留待集成环境。


## Session 24: MAIC-15C-6 讲稿逐步同步绘图与课堂控制完成
<!-- trellis-session: v=2 fp=baa11ff5afc2975d -->

**Date**: 2027-01-01
**Task**: MAIC-15C-6 讲稿逐步同步绘图与课堂控制完成
**Branch**: `docs/openmaic-integration-plan`

### Summary

完成讲稿-绘图-字幕时间线同步、暂停/变速/插话/断线恢复与失败降级；双科隔离课堂演练通过，任务归档。

### Main Changes

- app/openmaic_svg.py 生成 captions/timeline（speech_index、duration_ms）并纳入 planVersion 与 metadata。
- visual_plan.template.html 增加字幕、时间线绘制、clock/interrupt/disconnect/restore 指令、序号幂等与同步暂停可读降级；宿主会话禁用组件自身控制。
- openmaic_board_assignment.add_visual 为 heat/circles 原路径插入共源非计分绘图分段；修复数学圆弧越界；openmaic_local sync 演练模式与 RehearsalGateway 映射。
- OpenMaicTeaching 处理 visual_report/visual_init；InteractiveIframeHost 注入补丁桥接 hold/release/速度/VISUAL_SYNC。
- 新增 tests/test_openmaic_visual_sync.py、scripts/openmaic_visual_sync_browser.mjs，并扩展 SVG 浏览器协议演练（变速/fallback 报告）。

### Git Commits

| Hash | Message |
|------|---------|
| `58f31a3` | feat: add MAIC15C-6 script-visual sync |

### Testing

- [OK] unittest 全量 697 项通过；OpenMAIC 专项 152 项通过；test_openmaic_svg + test_openmaic_visual_sync 8 项通过。
- [OK] node scripts/openmaic_svg_browser.mjs /private/tmp/maic15c6 六组 OK（含 clock/interrupt/restore/rate/fallback 断言）。
- [OK] 双科隔离课堂 E2E（/private/tmp/maic15c6-sync，1440 深色）退出码 0：physics/maths visual sync OK、Teaching rehearsal passed、Sector reveals OK、分配撤销 OK；bridge_log 全部 ok。
- [OK] frontend tsc -b 与 oxlint 通过。

### Status

[OK] **Completed**

### Next Steps

- 推进 MAIC-15C-7 多学科盲测与人工验收：真实冷生成、缓存对照、教师逐项审核与桌面明暗验收。
