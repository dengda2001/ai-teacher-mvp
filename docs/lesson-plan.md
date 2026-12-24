# 教材结构默认教学计划（T43.2）

2026-12-24 · 实现 `app/lesson_plan.py` · 测试 `tests/test_lesson_plan.py` · 夹具 `tests/fixtures/t43/`

T43.2 消费 T43.1 的 `source-units-v1`，在不调用任何模型的情况下生成有序、可校验的讲解分段（`source-plan-v1`）。本项保持离线，不切换现有教学图；T43.3 再接入运行时、版本复用与回退。计划只控制讲解边界，不改写原教材、题目审核、评分或掌握规则。

## 计划契约（`source-plan-v1`）

| 字段 | 含义 |
|---|---|
| `schema` / `rules_version` | `source-plan-v1` / `default-plan-v1`（规则版本随结构或分组规则变更递增）。 |
| `status` / `reason` | `ok`，或原文缺失/摘要不符时 `degraded`（`targets=[]`，保留诊断，不伪造计划）。 |
| `source` | 原文相对路径与 SHA-256。 |
| `targets[]` | 按原文顺序的目标（`section[id]`）：`target`、`title`、`segments[]`、`diagnostics[]`。 |
| `segments[]` | `segment_id`（`{target}:seg:{n}`，仅作稳定序号）、`target`、`order`、`title`、`display_intent`（`explain`/`list`/`formula`/`table`/`figure`/`experiment`）、`main_units`（主讲来源单元，恰好归属一次且保序）、`context_units`（可跨段重复的必要上下文，不计重复教学）、`assets[]`（图示素材：`unit_id/kind/kinds/available/title/locator`）、`source`（路径、摘要和主讲/上下文单元的行列/元素定位）、`legacy_block_ids`（传入旧块时的映射）、`diagnostics`。 |
| `diagnostics` | 结构诊断与计划诊断（如跨目标引用被忽略并记录）。 |
| `summary` | 目标、段、主讲单元、上下文引用和素材计数。 |
| `legacy` | 可选：`{status, blocks: [{legacy_id, target, kind, match, units}]}`，仅引用旧 `lesson_block` 映射，用于验证旧块链路。 |

## 默认分组规则（零模型调用）

1. **可教单元**：`target` 非空、`visibility=student`、`role=content`、非容器、非例题/练习/解答子树；章节页眉页脚的 `target` 为空内容不计入。每个可教单元在所有 `targets` 中只作为 `main_units` 出现一次。
2. **按原文边界聚合**：`eyebrow`/`heading` 开启新组；若当前组只有标题而尚无正文则继续随正文；只有标题的分组并入相邻正文组，短标题不会单独成段。连续的短段落、公式与列表不按固定长度上限再切（“短段无需再切”）。
3. **实验保持共同可见**：同一 `experiment` 容器下的标题、安全须知、图示与步骤默认归为一段（不超过 `EXPERIMENT_STAGE_CHARS=1600` 字符时整体保留）；超过时仅在列表子项边界拆阶段，并在后续阶段以 `context_units` 重复标题/安全须知/图示和对应素材，图示不因拆段丢失。
4. **列表按阶段分组**：普通列表超过 `LIST_STAGE_MAX_ITEMS=4` 项或 `LIST_STAGE_CHARS=600` 字符时，在 `list_item` 边界分组（不切单个子项、不重叠、保序），后续阶段把标题作为 `context_units`，标题带 `(i/n)` 便于阅读。分段数量不设 4 段上限，正文不截断到 500 字符。
5. **证明与推导不拆**：标题（如证明小节的 `h4`）之后的连续假设、推导公式、步骤说明与结论归为同一组；不因长度、公式数量或“最多四段”限制拆开假设与结论（真实金融数学 `series-saving`/`loans` 的 `formula-proof` 均保持单段）。
6. **显式图文引用优先**：不按关键词猜测图归属。图单元默认与其所在原文顺序组同段并登记 `assets`；后续段的正文若通过显式 `references`（`#anchor`/ARIA 解析到图示单元）再次引用同一图，则把该图加入后续段的 `context_units` 与 `assets`，主讲归属仍只有一次（“同图多段引用”）。
7. **题解边界与诊断**：例题/练习/解答/`teacher` 单元不进入默认计划；不可用资源（缺图、动态嵌入）不当作可教图示。跨目标显式引用被忽略并写入 `diagnostics`（`cross_target_reference_ignored` 等）。
8. **安全回退**：默认分组先经过校验器；若未通过，按原文顺序回退为逐可教单元分段（`diagnostics` 记录 `plan_fallback_original_order` 与前 20 条错误），回退结果再次校验；原文缺失/摘要不符则返回 `degraded` 计划并保留 `source_missing` / `source_digest_mismatch`。

## 校验器（`source-plan-check-v1`）

`validate_default_plan(plan, structure, legacy_alignment=...)` 返回 `{schema, valid, errors[], warnings[], stats}`；错误均带 `code/message` 及可定位的 `target`、`segment_id`、`unit_id` 等字段：

| 错误码 | 触发 |
|---|---|
| `structure_degraded` / `plan_degraded` / `invalid_schema` | 原文或计划已降级/版本不符；`source_mismatch` 表示计划摘要与原文不一致。 |
| `unknown_target` / `duplicate_target` / `segment_order_mismatch` / `duplicate_segment_id` / `empty_segment` | 目标被改名或未知、段顺序/标识异常或空段。 |
| `out_of_order` | 主讲单元在段内或跨段未按原文顺序，或段被换序（即使标题被改名）。 |
| `duplicate_main_unit` / `missing_unit` / `unknown_unit` | 主讲重复归属、可教单元漏教（附 `target/unit_id/order/plan_target_present`）或引用不存在的单元。 |
| `cross_target_unit` / `cross_target_segment` | 主讲/上下文/段引用了其他目标的单元。 |
| `wrong_image` / `missing_asset` / `duplicate_asset` | 错图（未知、非图示、跨目标、不可用/未公开、未挂在本段；带 `reason`），段内图示未登记或重复登记。 |
| `solution_reference` | 主讲、上下文或素材引用了未公开解答（`visibility=teacher` / 解答容器及其子树）。 |
| `not_teachable_unit` | 引用了容器、例题/练习、不可用资源等非可教正文。 |
| `legacy_block_unmapped`（warning） | 传入旧块对齐结果时，旧讲义块未映射到计划来源单元。 |

未公开解答引用会同时在主讲/上下文/素材三处被检查；`missing_unit` 完整列出漏项，满足“失败按原顺序安全返回或报告缺失”。

## 样本与结果

| 样本 | 目标与结果 | 校验 |
|---|---|---|
| 物理实验（`data/source/ch23.html`，`filament`） | 全章 10 目标 / 20 段 / 114 主讲单元 / 18 上下文引用 / 4 素材；实验为 1 段：标题、`Safety`、接线图 SVG、6 项方法步骤同段（`display_intent=experiment`，assets=1）。前 3 项列表与 3 张伏安图按 2 阶段拆分，图与第 3 项同段，后续阶段重复 eyebrow/heading 上下文。 | `valid=true`，`errors=[]`；旧 `lesson_struct` 59 块全部映射（`filament:b5/b6/b7` 落在实验段，`b4` 列表块映射到两段列表子项）。 |
| 数学证明（`didnt check/Maths/7. financial_maths.html`，`loans` / `series-saving`） | 全章 14 目标 / 48 段 / 184 主讲单元 / 7 上下文引用 / 1 素材。`loans` 的 “The repayment formula follows from present value” 整段 8 个单元（假设句、5 个公式与 3 个说明）同段；`series-saving` 的 “The finite sum follows from subtraction” 证明链同段。 | `valid=true`，`errors=[]`。 |
| `minimal_maths_proof` 夹具 | 2 段：章节导语；证明段 10 单元，`Assumption` 到 `Conclusion` 完整，正文长度 > 500 字符未截断。 | `valid=true`，见 `tests/fixtures/t43/minimal_maths_proof.plan.json` / `.check.json`。 |
| `minimal_long_list` 夹具 | 20 项列表拆为 5 个阶段（> 4 段上限），每段 4 项，标题带 `(1/5)…(5/5)`，后续段重复标题上下文。 | `valid=true`。 |
| `minimal_reused_figure` 夹具 | 图在 “Reading the diagram” 段主讲一次；在 “Applying the diagram again” 段作为 `context_units` 重复引用，两段都登记素材。 | `valid=true`。 |
| `minimal_short_paragraphs` 夹具 | 3 个短段落 + 1 个公式保持 1 段，不再切分。 | `valid=true`。 |
| `minimal_renamed_reordered` 夹具 | 显示标签改为 Z/A 且 section 顺序为 `second-topic`、`first-topic`；计划仍按原文顺序输出，目标/单元身份来自结构路径。 | 改名后仍 `valid=true`；改名并交换段顺序后 `out_of_order`。 |

### 可读差异样例（`diff_plans`）

对 `minimal_renamed_reordered.plan.json` 交换第一个目标的两段、并改名段标题后运行 `diff_plans(baseline, candidate)` 的实际输出：

```text
~ second-topic:1 | title: 'Renamed heading Z' -> 'Renamed title 1'; main: 3 -> 2 units
~ second-topic:2 | title: 'Step omega' -> 'Renamed title 2'; main: 2 -> 3 units
```

对应的校验器报告 `out_of_order`（段被换序，身份不依赖标题）；仅改名、不换序时校验仍通过。

## 夹具与复现命令

夹具 HTML + `.units.json` 由 T43.1 生成；`.plan.json` / `.check.json` 由本模块生成并由 `tests/test_lesson_plan.py` 漂移校验：

- `minimal_physics_experiment`（物理实验：安全须知 + 接线图 + 6 步方法）
- `minimal_maths_proof`（数学证明：假设、公式链、结论，长度 > 500）
- `minimal_long_list`（20 项长列表，跨 5 阶段）
- `minimal_reused_figure`（同一图被两段正文显式引用）
- `minimal_short_paragraphs`（短段落不拆）
- `minimal_renamed_reordered`（改名换序夹具）

```sh
# 从 T43.1 结构夹具生成默认计划与校验结果
.venv/bin/python -m app.lesson_plan build tests/fixtures/t43/minimal_maths_proof.units.json \
  --output tests/fixtures/t43/minimal_maths_proof.plan.json \
  --check-output tests/fixtures/t43/minimal_maths_proof.check.json

# 校验已有计划；不通过时退出码 1
.venv/bin/python -m app.lesson_plan validate \
  tests/fixtures/t43/minimal_maths_proof.units.json \
  tests/fixtures/t43/minimal_maths_proof.plan.json

# 可读差异
.venv/bin/python -m app.lesson_plan diff baseline.plan.json candidate.plan.json

# 真实章节：先提取结构，再生成计划；可同时验证物理旧 lesson_struct 块映射
.venv/bin/python -m app.source_units extract data/source/ch23.html --root . --output /tmp/t43-ch23.units.json
.venv/bin/python -m app.lesson_plan build /tmp/t43-ch23.units.json \
  --lesson-struct data/lesson_struct.json \
  --output /tmp/t43-ch23.plan.json --check-output /tmp/t43-ch23.check.json

.venv/bin/python -m app.source_units extract \
  "data/source/new-book/didnt check/Maths/7. financial_maths.html" --root . \
  --output /tmp/t43-maths.units.json
.venv/bin/python -m app.lesson_plan build /tmp/t43-maths.units.json \
  --output /tmp/t43-maths.plan.json --check-output /tmp/t43-maths.check.json

# 定向与全量测试、离线评测
.venv/bin/python -m unittest tests.test_lesson_plan -v
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m app.eval
```

边界：本项只产出离线默认计划与校验；未接入 `runtime/teaching/nodes.py`、`state.py`、数据库或 API，未调用模型，未修改前端或独立验收教材（T48/T49）。`data/bank-review-v3/review.sqlite` 与独立导出仓库不是本项依赖。
