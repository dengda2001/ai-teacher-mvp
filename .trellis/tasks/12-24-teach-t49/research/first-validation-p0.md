# T49 长度、面积与体积独立验收 · P0 首验报告（已冻结）

- 冻结时间：2026-12-24（Asia/Shanghai）
- 代码提交：`0f3cd87`（T43.3 实现提交；之后 `886853d`/`2355041` 仅归档与日志，不改变代码树）
- 配置：默认 `AIT_PLAN_LANGUAGE=en`，不覆盖规则/素材版本，不启用 T43.4；无真实模型调用
- 原始样本：`data/source/new-book/Maths/3. length_area_volume.html`
- 样本 SHA-256（实测与 PRD 一致）：`1c25e4d55f3acecfa628a0f724c9d41fe430d6afae9dab771bad5b956ffca241`
- 环境输入：本地 V3 快照 `data/bank-review-v3/review.sqlite`（gitignored）与独立导出仓库 `../ai-teacher-extract/out`（本机存在；干净检出缺这两项输入，按 `docs/question-bank.md` 获取/重建）
- 结论：**P0 首验失败（阻塞于正常导入阶段）**。未改代码、未写章节特例、未自动发布。与 T48 报告均在修复前冻结。

## 1. 输入与导出现状

| 项目 | 实测 |
|---|---|
| V3 snapshot chapter | `maths-3-length-area-volume`，path `Maths/3. length_area_volume.html`，sha 与样本一致，flags `[]` |
| `chapter.content` | knowledge_points 12，equations 34，visuals 54，**lesson_blocks 0**，examples 0，media_audit null |
| `worked_example` 行 | **0** |
| `candidate` 行 | 19：全部 numeric，**19 条 `skill_id=NULL` 且 `map_skill`**；10 条带 media（`verify_asset_rendering`）；含 `drawing` ×1、`check_subparts` ×1、`numeric_unit_suspect` ×3、`numeric_calc_mismatch`/`numeric_unit_mismatch`/`numeric_value_mismatch` 等数值审核标记；全部无 `extracted_spec`（部分数值候选有 `numeric_spec_missing` 等） |
| 独立导出 `../ai-teacher-extract/out` | corpus 行存在；`lesson_blocks=0`、`examples=0`、`questions=19`、`equations=34`、`visuals=54`、`scripts=2` |
| 视觉资源文件 | 54 个 visual 路径均存在于导出 assets；源 HTML 另有 4 个 `<canvas>` 动态图（见下） |
| 跨章链接 | 源 HTML `#overview` 的 start-card 有 `<a href="real_numbers.html">Real Numbers</a>`（相对跨章链接）；未将其当成本章插图/视觉素材；临时基库未导入目标章 `maths-1-real-numbers`（快照中存有该章，未在本章配置中引入） |

## 2. 正常导入流程尝试（全新临时库、未修改教材/代码）

1. 初始化全新临时基库：`.venv/bin/python -c "from app.seed import seed_ch23; seed_ch23('/tmp/t49-validation/course.sqlite')"`。
2. 手工配置（最小数据驱动配置，不含章节代码/提示词特例；完整内容见 `research/first-validation-manual-plan.json`，SHA-256 `0c898d014cdd4bd001328b01eebcd5e74817ffd1db67e3bcb88348a4181e95c8`）：
   - `chapter_id=maths-3-length-area-volume`、样本 sha、`subject_code=maths`、`ordinal=5`
   - `skills=["units"]`（从快照 knowledge_points 选取的单一教学节点，用于触发正常导入校验）
   - `practice={}`（未提供人工评分规格/技能映射）
3. 通用命令：

```sh
.venv/bin/python -m app.course_import \
  data/bank-review-v3/review.sqlite \
  /tmp/t49-validation/manual-plan.json \
  /tmp/t49-validation/course.sqlite
```

4. 结果：`read_course` 校验章节/SHA 通过；`stage_course` 在写库前抛出：

```text
ValueError: 教学节点缺讲义或关联了其他章节
```

- 退出码：1；耗时约 0.18 s（`time.perf_counter` 包裹子进程）。
- 触发位置：`app.course_import.stage_course` 讲义校验；根因是导出/审核快照 `lesson_blocks` 为空（0 条）。
- 临时库未写入新章节：`chapter` 仍仅物理 ch23（1 行），`lesson_plan_version` 仍仅物理章 1 行；无自动发布、无新增题/学生数据。

## 3. 通用来源结构/默认计划预检（旁路，不替代导入）

```sh
.venv/bin/python -m app.source_units extract \
  "data/source/new-book/Maths/3. length_area_volume.html" --root . --output /tmp/t49-validation/units.json
```

- `source-units-v1`：status ok；units 632（block 67、equation 24、eyebrow 15、figure 43、heading 87、note 19、paragraph 310、question 19、resource 4、section 12、solution 27、table 5）。
- 诊断：`dynamic_resource` ×4 —— 第 207 行第 6353 列 element 2009、第 207 行第 9388 列 element 2083、第 207 行第 12291 列 element 2175（`solidCanvas`/`netCanvas`/`assemblyCanvas`，均为 `canvas.shape-canvas`，带拖拽/键盘提示的 `aria-label`），以及第 211 行第 206 列 element 2575（另一处 canvas）。4 个 canvas 被标为不可用资源，未执行页内脚本。
- 图示分布：43 个 figure 中 30 个在普通 block、11 个在 question 容器内、1 个直接在 section、1 个在 solution/question 内；默认计划 summary 为 targets 12 / segments 63 / main_units 242 / context_references 0 / **assets 29**；`validate_default_plan` 通过（errors 0，warnings 0），计划诊断为 `dynamic_resource` ×4、`cross_target_reference_ignored` ×1（overview↔studio / workbook↔cuts 的页内链接跨目标）。几何图（Pythagoras、平面面积表、圆/扇形、梯形、立体、展开图、切割等）与表/公式在来源单元中保留；图注/尺寸标注文本随 figure/paragraph 保留，但因导入阻塞未做课堂图文对照验证。
- 源 HTML 有 26 个 `<sub>`、2 个 `<sup>`（如 `1 m³ = 1 000 000 cm³`、圆公式单元 `C = 2πr = πd` / `A = πr²`）；课堂渲染未验证。
- 例题识别：源 HTML 有 “Worked example” 文本及 `worked-step`/`worked-steps` 步骤类，但无通用 `worked`/`worked-example` 卡片类；来源单元产出 `example` 数 0，快照 `worked_example` 行 0。无法据此完成例题去重/题解边界首验。

## 4. 逐项目验收对照

| 验收项 | 结果 |
|---|---|
| 保留首次无修改导入报告，逐项目对照原文与可用教学素材 | 已冻结本报告；导入在 `stage_course` 失败，无法完成入库后图文对照。原文侧已记录 43 个 figure、4 个动态 canvas、跨章 `real_numbers.html` 链接、单位/面积/体积公式与图注。 |
| 覆盖报告、题目审核与学习证据 | **未到达**：章节未入库，不能生成 lesson/coverage/evidence。入库前快照事实：19 条候选全无 skill 映射、10 条带媒体、0 worked_example、无 extracted_spec；无自动审核/发布发生。 |
| 备课来源、重复开课复用、异常降级 | **未到达**：正常导入未创建 chapter/plan version，无法开课验证；旁路来源结构与默认计划生成通过校验，但未接入导入；4 个动态 canvas 以 `dynamic_resource` 标为不可用资源。 |
| 抽查设问闭合与例题去重 / 图文关联 | **未到达**：19 条候选无技能映射与评分规格，源/快照 worked_example 0；几何图与题干关联仅能停在快照 `candidate.media` 标记层，不能验证课堂对照、设问闭合或去重。 |
| 专属代码或提示词才能通过即失败 | 未新增任何章节专属代码/提示词；失败为导出/导入数据缺口与通用提取规则不足，按规则记录失败。 |

## 5. 失败阶段记录

| 阶段 | 状态 | 原因/证据 |
|---|---|---|
| 1 样本摘要核对 | 通过 | 实测 sha 与 PRD 一致 |
| 2 导出/审核快照输入 | **缺失** | 导出及 V3 `chapter.content.lesson_blocks=0`、`examples=0`、`worked_example=0`（19 条题仅在 `candidate` 表） |
| 3 正常导入 `app.course_import.stage_course` | **失败** | `ValueError: 教学节点缺讲义或关联了其他章节`（`content["lesson_blocks"]` 空） |
| 4 计划版本/备课来源/复用/降级 | 未到达 | 导入失败未建 chapter；旁路预检仅供对照 |
| 5 覆盖/审核/学习证据/PC 首验 | 未到达 | 同上 |
| 6 题目/例题/图文/设问闭包首验 | 未到达 | 19 候选无 skill 映射/评分规格；0 worked_example；图注与题干对照未能进入课堂验证 |

## 6. 结论与后续共性修复候选（未在首验阶段实施）

- T49 P0 首验结论：**失败（阻塞在正常导入的讲义缺失）**，与 T48 在同一实现提交、同一配置、独立临时库上冻结；不修改教材、不写特例、不自动发布。
- 与 T48 共同暴露的共性缺口：导出/快照 `lesson_blocks` 为空而来源 HTML 有可教学正文；快照 `worked_example` 为 0 且源模板未被通用规则识别为 example；图/动态资源替代说明与空白文本图未充分进入计划/待审诊断；独立章节缺少技能映射与练习评分规格的人工配置。所有修复须在两份首验报告冻结后按通用方式评估，不得用 T48/T49 课本写章节特例。
