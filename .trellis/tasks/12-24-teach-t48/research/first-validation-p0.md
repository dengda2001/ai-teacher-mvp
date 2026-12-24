# T48 化学平衡独立验收 · P0 首验报告（已冻结）

- 冻结时间：2026-12-24（Asia/Shanghai）
- 代码提交：`0f3cd87`（T43.3 实现提交；之后 `886853d`/`2355041` 仅归档与日志，不改变代码树）
- 配置：默认 `AIT_PLAN_LANGUAGE=en`，不覆盖规则/素材版本，不启用 T43.4；无真实模型调用
- 原始样本：`data/source/new-book/Chem/chemical_equilibrium.html`
- 样本 SHA-256（实测与 PRD 一致）：`f5cf52b0084eb6c9730a79531e429dba75e441862bb1bc8e69bbcc4dca72795a`
- 环境输入：本地 V3 快照 `data/bank-review-v3/review.sqlite`（gitignored）与独立导出仓库 `../ai-teacher-extract/out`（本机存在；干净检出缺这两项输入，按 `docs/question-bank.md` 获取/重建）
- 结论：**P0 首验失败（阻塞于正常导入阶段）**。未改代码、未写章节特例、未自动发布。报告先冻结，待两份首验都保存后再评估共性修复。

## 1. 输入与导出现状

| 项目 | 实测 |
|---|---|
| V3 snapshot chapter | `chem-chemical-equilibrium`，path `Chem/chemical_equilibrium.html`，sha 与样本一致，flags `["empty_export"]` |
| `chapter.content` | knowledge_points 8，equations 47，visuals 3，**lesson_blocks 0**，examples 0，media_audit null |
| `worked_example` 行 | **0** |
| `candidate` 行 | 15：numeric 4（`example-1..4/quiz-inline-1`，无 extracted_spec）、mc 9（review-q1..q10，`skill_id=NULL` 且 `map_skill`/`no_extracted_spec`）、mixed 2（sec-sample-1/2，`skill_id=NULL`、`check_subparts`/`map_skill`/`no_extracted_spec`）；**11 条无 skill 映射，15 条全部 `no_extracted_spec`** |
| 独立导出 `../ai-teacher-extract/out` | corpus 行存在；`lesson_blocks=0`、`examples=0`、`questions=0`、`equations=47`、`visuals=3`、`scripts=3` |
| 视觉资源文件 | 3 个 visual 路径均存在于导出 assets；但 3 个图均无对应 `worked_example`/教材练习映射，1 个为内嵌 `<video>` |

## 2. 正常导入流程尝试（全新临时库、未修改教材/代码）

1. 初始化全新临时基库：`.venv/bin/python -c "from app.seed import seed_ch23; seed_ch23('/tmp/t48-validation/course.sqlite')"`（仅含物理 ch23 的隔离临时库）。
2. 手工配置（最小数据驱动配置，不含章节代码/提示词特例；完整内容见 `research/first-validation-manual-plan.json`，SHA-256 `3a7f6d8ce49cf02198fe6546fd2fb8e19e18ff9755703b51f6e3dcdf347993ac`）：
   - `chapter_id=chem-chemical-equilibrium`、样本 sha、`subject_code=chemistry`、`ordinal=1`
   - `skills=["equilibrium"]`（从快照 knowledge_points 选取的单一教学节点，用于触发正常导入校验）
   - `practice={}`（无人工评分规格输入）
3. 通用命令：

```sh
.venv/bin/python -m app.course_import \
  data/bank-review-v3/review.sqlite \
  /tmp/t48-validation/manual-plan.json \
  /tmp/t48-validation/course.sqlite
```

4. 结果：`read_course` 校验章节/SHA 通过；`stage_course` 在写库前抛出：

```text
ValueError: 教学节点缺讲义或关联了其他章节
```

- 退出码：1；耗时约 0.17 s（`time.perf_counter` 包裹子进程）。
- 触发位置：`app.course_import.stage_course` 对 `teach <= {b["knowledge_point_id"] for b in content["lesson_blocks"] if b.get("text")}` 的校验；根因是导出/审核快照 `lesson_blocks` 为空（0 条），而非手工配置的节点不存在。
- 临时库未被写入新章节：导入后 `chapter` 仍只有物理 ch23（1 行），`lesson_plan_version` 仍只有物理章的 1 行；没有自动发布、没有新增题或学生数据。

## 3. 通用来源结构/默认计划预检（旁路，不替代导入）

使用 T43.1/T43.2 通用工具对同一份已跟踪原 HTML 只读提取（零模型）：

```sh
.venv/bin/python -m app.source_units extract \
  data/source/new-book/Chem/chemical_equilibrium.html --root . --output /tmp/t48-validation/units.json
```

- `source-units-v1`：status ok；units 413（block 37、equation 47、eyebrow 11、figure 3、heading 59、note 8、paragraph 211、question 9、section 8、solution 12、table 8）；摘要 `f5cf52b0…295a`。
- 诊断：`unknown_embed` ×1 —— 第 230 行第 1 列，element 343：figure 内 `<video autoplay controls id="animation" loop muted playsinline>`（T48 PRD 所提内嵌视频）。该 figure 的 `aria-label` 为 “Animated particle comparison of reversible equilibrium and idealised complete one-way conversion”，但提取到的 caption 仅为 “Speed 18-second loop · works offline”，`title/description/alt` 为空；未发现额外替代说明文本，图单元被标为 `resource / unavailable`，需在导入/课堂侧作为待审项暴露，不能静默漏教。
- 上下标/可逆反应文本在来源单元中保留（例：equation 单元 56 `aA + bB ⇌ cC + dD` / `K_{c} = ([C]^{c}[D]^{d})/([A]^{a}[B]^{b})`；源 HTML 含 230 个 `<sub>`、159 个 `<sup>`、27 个 `⇌`）。因正常导入阻塞，未验证课堂渲染。
- 另发现两个独立内联图 `<svg id="concentrationGraph">` / `<svg id="rateGraph">`（位于 `section#equilibrium`，第 226 行）带 `aria-label` 但无 `<figure>`/`<title>`/`<desc>`/`aria-labelledby`，在来源单元中 `figure.content.caption/title/description/alt` 均为空；`is_teachable` 因文本为空不纳入默认计划。默认计划 summary 为 targets 8 / segments 42 / main_units 196 / context_references 0 / **assets 0**；`validate_default_plan` 通过（errors 0，warnings 0），计划诊断为 `unknown_embed` ×1、`cross_target_reference_ignored` ×1（review 段链接 overview）。这意味着**两个空白文本图示未进入计划主讲/素材**，是对照原文与可用教学素材时的静默漏项风险。
- 例题识别：源 HTML 的 worked examples 使用 `article.card.calc-card`（`Example 1 · Calculate Kc` 等），不含通用识别词 `worked`/`worked-example`；来源单元产出 `example` 数 0，快照 `worked_example` 行 0。无法据此完成“例题去重/例题边界/题解不泄露”的首验核对。

## 4. 逐项目验收对照

| 验收项 | 结果 |
|---|---|
| 保留首次无修改导入报告，逐项目对照原文与可用教学素材 | 已冻结本报告；导入在 `stage_course` 失败，无法完成入库后对照。原文侧已记录 3 个图/视频（2 个空白文本 SVG + 1 个内嵌视频）、上下标保留、worked examples 未被通用规则识别。 |
| 覆盖报告、题目审核与学习证据 | **未到达**：章节未入库，不能生成 lesson/coverage/evidence。入库前快照事实：15 candidates 全部无 extracted_spec、11 无 skill 映射、0 worked_example；无自动审核/发布发生。 |
| 备课来源、重复开课复用、异常降级 | **未到达**：正常导入未创建 chapter/plan version，无法开课验证；旁路来源结构与默认计划生成通过校验，但未接入导入路径；内嵌视频被 `unknown_embed` 标记为不可用资源。 |
| 抽查设问闭合与例题去重 | **未到达**：15 条候选（4 数值、9 选择、2 混合）缺提取规格/技能映射；0 条 worked_example；源例题模板未被识别为 example 边界，无法验证设问闭合、答案边界与去重。 |
| 专属代码或提示词才能通过即失败 | 本次未新增任何章节专属代码/提示词；失败为导出/导入数据缺口与通用提取规则不足，按规则记录失败。 |

## 5. 失败阶段记录

| 阶段 | 状态 | 原因/证据 |
|---|---|---|
| 1 样本摘要核对 | 通过 | 实测 sha 与 PRD 一致 |
| 2 导出/审核快照输入 | **缺失** | 导出及 V3 `chapter.content.lesson_blocks=0`、`examples=0`、`worked_example=0`；V3 flags `empty_export` |
| 3 正常导入 `app.course_import.stage_course` | **失败** | `ValueError: 教学节点缺讲义或关联了其他章节`（`content["lesson_blocks"]` 空） |
| 4 计划版本/备课来源/复用/降级 | 未到达 | 导入失败未建 chapter；旁路预检仅供对照，不作为通过 |
| 5 覆盖/审核/学习证据/PC 首验 | 未到达 | 同上 |
| 6 题目/例题闭合与去重 | 未到达 | 快照候选缺规格/映射；源例题边界未识别 |

## 6. 结论与后续共性修复候选（未在首验阶段实施）

- T48 P0 首验结论：**失败（阻塞在正常导入的讲义缺失）**，保留为原始冻结结果；不因本报告修改样本、写章节特例或自动发布。
- 待 T49 首验报告同样冻结后再做共性修复评估；候选方向包括：导出 `lesson_blocks` 缺失时从 T43.1 来源单元按通用结构补齐讲义（不伪造旧块）；支持独立 `<svg>`/`<figure>` 的 `aria-label` 及 `<video>` 替代说明进入来源单元/待审诊断；对非标准 worked-example 模板做通用识别或明确待审；为独立章节补齐人工配置（技能/practice 评分规格）与审核流程。上述均未在本次首验前实施。
