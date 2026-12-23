# T10 · ch23 教师审核清单与缺口报告

日期：2026-12-23 · 分支：`feat/m1a-data-llm` · 性质：只读内容审计，不是教师批准记录。

本文件只列现状、证据、审计发现和待教师填写的事项；**未批准任何题目，未修改生产代码、测试或数据，未改动 `data/ch23_legacy.sqlite` / `.idea/`，未勾选 PRD 验收框**。所有数据库结论来自 `/tmp/t10_audit.sqlite` 临时库（`.venv/bin/python -m app.seed ch23 --db /tmp/t10_audit.sqlite`）及对 `data/bank-review-v3/review.sqlite` 的只读查询；`data/source/ch23.html` 的 SHA-256 实测为 `eaf09806cfaf05ddffe40ac20adfd039865a684b7d9b7721399377322c18592f`，与 V3 快照、`docs/material-audit.md` 一致。

## 1. 数量与结构核对

| 要求 | 实测 | 结论 |
|---|---|---|
| 9 个可教点 | `knowledge_point` 共 10 行：`heat`、`filament`、`grid`、`home`、`earth`、`fuse`、`rcd`、`energy`、`water` 9 个 `is_teachable=1`；`formula-sheet` 为 `is_teachable=0` 工具节 | 数量对齐 |
| 8 例题 | 8 条 `purpose=0` 的 `item`/`item_version`：x1 heat、x3 filament、x6 grid、x7 home、x8 earth、x9 fuse、x11 energy、x12 water | 数量对齐 |
| 14 道原练习 | 14 条 `purpose=1`：Q1,2,5,6,11,12,13,14,15,16,19,20,21,22；其中 Q5 绘图题 `item.status=1` 退役、`gradeable=0`，新选择实际提供 13 条 | 数量对齐，Q5 已隔离 |
| 视觉 | 4 条 `visual`，全部挂在 `filament`：Figure 23.1/23.2/23.3 三张内联 SVG 导出为 `.svg`，实验电路 `figure.diagram` 导出为 `_4_svg.html`；3 个 SVG 通过 XML 解析，4 个文件均存在 | 静态资产存在；未做浏览器/手机实际渲染验收 |
| 表格/公式 | 2 张表（`heat` 的 “Symbols and units”、`home` 的 “Conductor colors”）已进入 `lesson_block`（kind=7）；7 条 `equation`；59 条 `lesson_block` | 已入库；未做前端视觉验收 |
| 练习阈值 | `heat/home/earth/fuse/energy/water`：`assessment_mode=0`、`min_evidence=2`、`threshold=0.75`；`filament`：`min_evidence=1`、`threshold=2/3`（Q5 退役后仅 Q6 可判分）；`grid/rcd/formula-sheet`：`assessment_mode=1`（explanation_only） | 与 `tests/test_seed_sqlite.py` 断言一致 |

### 1.1 知识点总表

| KP id | anchor | 标题 | 源定位 | 可教 | 例题 | 原练习（可判分） | min_evidence / threshold | 模式 | 审计备注 |
|---:|---|---|---|---|---|---|---|---|---|
| 1 | heat | Heat and electrical power | `ch23.html#heat` L46-52 | 是 | x1 | Q1、Q2（2） | 2 / 0.75 | evidence | 2 题，Q1 为 numeric，Q2 为 short_text |
| 2 | filament | Current, voltage, and a hot filament | `#filament` L54-156 | 是 | x3 | Q5（退役，0）、Q6（1） | 1 / 2/3 | evidence | Q5 只保留原版来源，不进新题池 |
| 3 | grid | High voltage reduces cable heating | `#grid` L159-167 | 是 | x6 | 无（0） | 0 / 1.0 | explanation_only | 仅讲解+例题，无练习 |
| 4 | home | Domestic supply and circuit layout | `#home` L168-172 | 是 | x7 | Q11、Q12（2） | 2 / 0.75 | evidence | Q12 为多小问文字题，需核对评分 |
| 5 | earth | Earthing and electric shock | `#earth` L173-177 | 是 | x8 | Q13、Q14（2） | 2 / 0.75 | evidence | Q13 混合题，Q14 多小问文字题 |
| 6 | fuse | Fuses and miniature circuit breakers | `#fuse` L178-182 | 是 | x9 | Q15、Q16（2） | 2 / 0.75 | evidence | Q16 多小问文字题，需核对评分 |
| 7 | rcd | Residual current devices | `#rcd` L183-187 | 是 | 无 | 无（0） | 0 / 1.0 | explanation_only | 无例题、无练习 |
| 8 | energy | Kilowatt-hours and electricity cost | `#energy` L188-192 | 是 | x11 | Q19、Q20（2） | 2 / 0.75 | evidence | 4.3 kWh 同源组见 T11 |
| 9 | water | Heating water and efficiency | `#water` L193-197 | 是 | x12 | Q21、Q22（2） | 2 / 0.75 | evidence | Q21 混合题，Q22 多中间字段 |
| 10 | formula-sheet | Formula summary | `#formula-sheet` L198 | 否 | 无 | 无 | 0 / 1.0 | explanation_only | 公式工具节，不进入教学进度（`test_progress_seed_and_mark` 期望 9 行） |

## 2. 14 道原练习逐题审计

术语：**numeric** = `llm/numeric_grade.py` 确定性判分，各 `fields` 等权；**mixed** = `answer_type=0` + `written`，`llm/mixed_grade.py` 计算整体 1 个单元 + 每个文字小问 1 个单元（`answer_spec_version=1` 的旧混合格式，非 `answer_type=4` 的 `multi_part`）；**short_text** = `llm/grader.py` 通用 LLM judge，按 `prompts/eval/judge.md` 与参考答案比对，无逐问 rubric/分值。V3 = `data/bank-review-v3/review.sqlite`，所有 ch23 candidate 状态仍为 `pending`。

| 题号 | 源定位/原始 ID | 种子 code / id | KP | 输入类型、字段与小问 | 参考答案（要点） | answer_spec / rubric | 判分路径 | 小问是否都可评 | 图示/表格依赖 | V3/源码核对与审计发现 |
|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | `ch23.html` L51；`heat:1` | `...:q:heat:1` / 9 | heat | numeric：`R`(Ω,tol .05)、`P`(W,tol .5)、`W`(J,tol 50) | R=12/3=4.0Ω；P=12×3=36W；t=240s；W=36×240=8640J | `practice.json` numeric，三字段 | 确定性 numeric | 是，3 问均有字段 | 无 | V3 无 flag，计算一致；`constraints.json` 标 `pilot_practice`（仅审核提示，未教师核准） |
| Q2 | L51；`heat:2` | `...:q:heat:2` / 10 | heat | short_text：Explain what is meant by resistance | 电阻是阻碍电流的量；R=V/I；单位 Ω；1Ω 定义 | `{"type":"short_text"}`，无 rubric | 通用 LLM judge | 单一概念题，可按要点部分给分；无显式评分点 | 无 | V3 无 flag；ch22 Q02 题干重复（V3 `ch22-resistance:q62870190`）；不是 heat 计算练习，却计入 heat 的 2 道题 |
| Q5 | L155；`filament:5` | `...:q:filament:5` / 11 | filament | 作图题；种子 `answer_type=3`、`gradeable=0` | 画串联回路：电源、开关、变阻器、电流表、灯泡；电压表并联灯泡 | `{"type":"short_text"}`；**无判分** | 不入新题池（`item.status=1`；T28 退役） | 否：文字不能证明绘图 | 依赖上方实验电路图；该图在 `filament` 的 visual 4 (`_4_svg.html`) 存在 | V3 标 `drawing`/`check_subparts`；`proposed_part` kind=drawing 待审；无文字改编版本，也无绘图判分器；不应作为已验收题目重新入池 |
| Q6 | L155；`filament:6` | `...:q:filament:6` / 12 | filament | numeric：`R1`(50Ω,tol .5)、`R2`(66.7Ω,tol .5)；written：`explanation` | 1.5/0.030=50Ω；3.0/0.045=66.7Ω；灯丝升温使晶格振动/碰撞增强，电阻增大，电流增长变慢，I–V 曲线变缓 | numeric + written rubric（“灯丝升温使电阻增大，电流随电压增长变慢，曲线斜率减小。接受等价表述。”） | mixed：计算 1 单元 + 解释 1 单元，各占 1/2；judge 不可用→待复核 | 是（需 LLM judge；空白/失败待复核） | 题干“Explain the graph shape”依赖 I–V 曲线；`filament` 的 Figure 23.2 存在，但 item `media=[]`，未绑定到题目 | V3 flag `check_written_part/check_subparts/numeric_multiple_results/compare_seed_spec`；V3 提取只列 R=66.7，种子补齐 R1；3 个 proposed_part 均 pending；T29 验收记录称教师审核延期 |
| Q11 | L171；`home:11` | `...:q:home:11` / 13 | home | numeric：`I_each`(0.2A,tol .01)、`I_total`(1.2A,tol .05)、`I_after`(1.0A,tol .05) | 每灯 46/230=0.20A；总 6×0.20=1.20A；断一灯后 5×0.20=1.00A | `practice.json` numeric，三字段 | 确定性 numeric | 是，3 问均有字段 | 无 | V3 flag `check_written_part/check_subparts/numeric_spec_missing/compare_seed_spec`；`numeric_spec_missing` 指提取器未识别，种子三字段与参考解一致；参考解末句“剩余灯仍为 230V”未被评分（题干未要求）；`pilot_practice` 待审 |
| Q12 | L171；`home:12` | `...:q:home:12` / 14 | home | short_text：1) 电能表功能 2) 配电箱功能 3) live/neutral/earth 颜色 4) 单极开关位置 | 电表测 kWh；配电箱分保护支路；棕/蓝/绿黄；开关接 live，断开隔离 appliance；参考解还多一句“大功率电器可能需要专用回路” | `{"type":"short_text"}`，无分问 rubric | 通用 LLM judge 整题判 | **有漏评风险**：4+ 个小问合并为一个 judge 裁决，无每问 rubric、无分值；部分答对只靠 judge 粗分 | 颜色依赖 `home` 的 “Conductor colors” 表（已入库） | V3 标 `check_subparts`，仅 1 条 pending proposed_part；参考解含题干未要求的额外句；**建议计入待审** |
| Q13 | L176；`earth:13` | `...:q:earth:13` / 15 | earth | numeric：`I_fault`(50A,tol .5)；written：`explanation` | 230/4.6=50A；earth bonding 把金属设施接保护接地系统，减小可触及金属部件间危险电压差（仅说保险丝断开不足） | numeric + written rubric | mixed：计算 1 单元 + 解释 1 单元，各占 1/2 | 是（需 LLM judge） | 无 | V3 flag 多项（`numeric_operand` 等）：提取值 230、“/”单位是错的；种子 50A 与源码一致；V3 proposed_part 2 条 pending；T29 验收记录称教师审核延期 |
| Q14 | L176；`earth:14` | `...:q:earth:14` / 16 | earth | short_text：1) 断地线时 live 碰金属壶壳的危险 2) 完好保护接地如何起作用 | 壶壳可能带 live 电压，人体形成到地电流，可致严重伤害/死亡；完整保护接地提供低阻故障路径，促使保护器件快速断电；停用并请合格人员检修 | `{"type":"short_text"}`，无分问 rubric | 通用 LLM judge 整题判 | **有漏评风险**：两问合并，无逐问评分点 | 无 | V3 标 `check_subparts`，仅 1 条 pending proposed_part；**建议计入待审** |
| Q15 | L181；`fuse:15` | `...:q:fuse:15` / 17 | fuse | numeric：`I`(2.0A,tol .05)、`fuse_rating`(3.0A,tol .01) | 460/230=2.0A；最小合适 3A（高于 2A 且在 3A 线缆限值内） | `practice.json` numeric，两字段 | 确定性 numeric | 是，2 问均有字段 | 无 | V3 flag `numeric_operand` 等：提取 460、“/”错误；种子 2.0A/3A 与源码一致；参考解多出的“熔断器串在 live”解释未被题干要求，也未评分 |
| Q16 | L181；`fuse:16` | `...:q:fuse:16` / 18 | fuse | short_text：1) 持续小过载机理 2) 大短路机理 3) 相对 fuse 的一点实用优势 | 双金属片受热不等膨胀弯曲脱扣；电磁铁在大电流下产生磁力快速脱扣；可复位（保险丝熔断需更换） | `{"type":"short_text"}`，无分问 rubric | 通用 LLM judge 整题判 | **有漏评风险**：三问合并，无逐问 rubric/分值；`docs/bank-pilot.md` 明确 “Q16 requires two mechanisms and an advantage” | 无 | V3 kind=`mixed`、flag `check_subparts`，仅 1 条 pending proposed_part；**建议计入待审** |
| Q19 | L191；`energy:19` | `...:q:energy:19` / 19 | energy | numeric：`W`(15,480,000J,tol 500,000) | 1kWh=3.6×10⁶J；4.3×3.6×10⁶=15.48MJ（2 位有效数字 1.5×10⁷J） | `practice.json` numeric，单字段 | 确定性 numeric | 是 | 无 | V3 flag `numeric_group_truncated/compare_seed_spec`（提取 15e6 / 0 不完整）；种子值正确；tol 500,000 较宽（接受 15.0–15.98MJ，兼容 1.5×10⁷ 两位有效数字），需教师确认；`constraints.json` 标 `exposure_family: kwh-4.3` |
| Q20 | L191；`energy:20` | `...:q:energy:20` / 20 | energy | numeric：`time_h`(0.9333h,tol .01)、`W_kWh`(8.4kWh,tol .05)、`cost_eur`(2.69EUR,tol .02) | t=(8/60)×7=0.9333h；W=9.0×0.9333=8.40kWh；cost=8.40×0.32=2.688→€2.69 | `practice.json` numeric，三字段 | 确定性 numeric | 是，但 `time_h` 是题干未要求的中间量 | 无 | V3 仅 `compare_seed_spec`；audit 表示一致；中间字段算 scaffolding 还是必填需教师决定；cost 容差 ±€0.02（约 €2.67–2.71）；`pilot_practice` 待审 |
| Q21 | L196；`water:21` | `...:q:water:21` / 21 | water | numeric：`W`(15,480,000J,tol 500k)、`delta_T`(55K,tol .5)、`m`(67.3kg,tol .5)；written：`reason1`、`reason2`（同组 `energy_losses`） | W=4.3×3.6×10⁶=15.48MJ；ΔT=55K；m=W/(4180×55)=67.3kg；两个不同原因（加热水箱/加热器、向环境散热等） | numeric + 两个 written rubric；`distinct_group=energy_losses` | mixed：计算 1 单元 + reason1 1 单元 + reason2 1 单元，各占 1/3；完全相同的规范化文本第二问 0；近义重复交给 LLM judge | 是（需 LLM judge） | 无 | V3 flag `check_written_part/check_subparts/numeric_group_truncated/compare_seed_spec`（提取 W=0）；种子值正确；W/ΔT 为中间字段；T29 记录：真实模型测试中“环境散热/周围空气散热”曾被判重复，教师需确认同义判定口径；`exposure_family: kwh-4.3` |
| Q22 | L196；`water:22` | `...:q:water:22` / 22 | water | numeric：`W_input`(180000J,tol 500)、`delta_T`(70K,tol .5)、`E_water`(146300J,tol 500)、`efficiency`(81.3%,tol .5) | t=120s；W_input=1500×120=180000J；ΔT=70K；E=0.50×4180×70=146300J；η=81.3% | `practice.json` numeric，四字段 | 确定性 numeric | 是，但 `delta_T` 为中间量 | 无 | V3 flag `numeric_group_truncated/numeric_unit_suspect/numeric_value_mismatch/compare_seed_spec`（提取 Ewater=300 错）；种子值正确；中间字段需教师确认 |

补充：V3 中 14 道题有 12 道带审核 flag；7 道题有 `numeric_audit.flags`；8 道题带 `compare_seed_spec`（Q6、Q11、Q13、Q15、Q19、Q20、Q21、Q22），抽查其种子值均与源码参考答案一致，V3 提取值（如 Q13=230、“/”；Q15=460、“/”；Q19 15e6；Q21 W=0；Q22 Ewater=300）只能作为提取异常证据，不能覆盖种子规格。V3 共 18 条 `proposed_part`（仅 Q6 3 条、Q13 2 条、Q21 2 条分问，其余各 1 条），全部 `status=pending`。

## 3. 8 道例题逐题审计

所有例题 `purpose=0`、`answer_type=3`、`gradeable=1`、`answer_spec={"type":"short_text"}`、`media=[]`；种子自动写入 `item_version.status=4`、`reviewed_by=1`、`review_note='seeded from ch23 source'`（非教师审核）。例题通过 `worked_example` 流程使用，不进入练习阈值计数。

| 例题 | 源定位/原始 ID | 种子 code / id | KP | 题干要点 | 参考答案（要点） | 判分/评分点 | 小问覆盖 | 图示/表格依赖 | 审计发现 |
|---|---|---|---|---|---|---|---|---|---|
| x1 | L50；`x2`（导出 ID） | `...:ex:heat:1` / 1 | heat | 20Ω、2.0A、3.0min，求 V、P、能量 | t=180s；V=40V；P=I²R=80W；W=80×180=14400J=14.4kJ | short_text 通用 judge（例题态） | V/P/W/换算齐全 | 无 | 与 Q1 同一单工作点模板（R/P/W），T11 需标相关题族；`docs/bank-pilot.md` 称 x2 |
| x3 | L154；`x6`（导出 ID） | `...:ex:filament:3` / 2 | filament | 灯泡 1.0V/0.020A、4.0V/0.040A，求两点电阻并解释变化 | 50Ω、100Ω；温度升高电阻加倍，晶格振动/碰撞增强；电压×4/电流×2，I–V 曲线弯曲 | short_text 通用 judge | 两电阻+解释齐全 | 涉及 I–V 曲线概念/Figure 23.2，item 未绑定 media | 无分问 rubric；例题答案与步骤已存 `solution_steps` |
| x6 | L166；`x10`（导出 ID） | `...:ex:grid:6` / 3 | grid | 100kW、2.0Ω 电缆，5.0kV 与 10.0kV 损耗比较 | I=20A→800W；I=10A→200W；减少 600W=75% | short_text 通用 judge | 两次电流/损耗/差值与百分比齐全 | 无 | `grid` 无练习，仅此例题 |
| x7 | L170；`x12`（导出 ID） | `...:ex:home:7` / 4 | home | 2.30kW 水壶与 1.15kW 加热器并联 230V，求电流/总电流，水壶开关断开后变化 | 10.0A、5.0A、总 15.0A；断开后 5.0A（另一支路仍有 230V） | short_text 通用 judge | 三计算+解释齐全 | 无 | 与 Q11、Draft B 同属并联支路/断开题族，T11 需标相关/同源 |
| x8 | L175；`x16`（导出 ID） | `...:ex:earth:8` / 5 | earth | live 碰接地金属壳，230V/2.0Ω 故障回路，求故障电流并解释低阻接地作用 | 115A；大电流使保护器件动作快速断开 live；实际断开时间取决于回路与器件 | short_text 通用 judge | 计算+解释齐全 | 无 | 无分问 rubric |
| x9 | L180；`x20`（导出 ID） | `...:ex:fuse:9` / 6 | fuse | 2.30kW/230V，3/5/13A 保险丝，线缆允许 13A，选最小合适值 | 10.0A；选 13A；熔断器串在 live，过流熔断；真实设备按厂家规格 | short_text 通用 judge | 电流+选择+说明齐全 | 无 | 参考解含额外说明（live/厂家），例题态展示 |
| x11 | L190；`x25`（导出 ID） | `...:ex:energy:11` / 7 | energy | 2.0kW、45min/天×5天、€0.30/kWh，求能量与费用，还给出焦耳 | 3.75h；7.50kWh；€2.25；2.70×10⁷J | short_text 通用 judge | 能量/费用/换算齐全 | 无 | 与 Q20、Draft C 同属费用/时间关系题族（且与 Draft C 同为 €0.30/kWh），T11 需标注意事项 |
| x12 | L195；`x29`（导出 ID） | `...:ex:water:12` / 8 | water | 2.0kW 水壶、0.50kg、20→80°C、效率 80%，求有用能/输入能/时间 | ΔT=60K；125400J；156750J；78.4s；余 31350J 加热容器/环境 | short_text 通用 judge | 能量/效率/时间齐全 | 无 | 无分问 rubric；与 Q22 同属水加热效率题族 |

## 4. 与源码、V3 审核快照的交叉检查

证据链：
- 源码 `data/source/ch23.html`（L46-198）逐段核对：14 个 `quiz-card`、14 个 `solution`、8 个 `worked`、4 个 `figure`、2 张表；每道原练习都有非空参考答案；8 道例题均有题干与分步解答。
- V3 快照 `data/bank-review-v3/review.sqlite`：ch23 `chapter.sha256` 与仓库源码哈希一致；`candidate` 14 条、`worked_example` 8 条，**全部 `status=pending`**；`proposed_part` 18 条全部 pending；`rubric_suggestion` 仅 3 条（Q20、Q1、Q2 各 1 条，来源于解题步骤），不足以覆盖全部评分点；`skill_suggestion` 对 ch23 无行（14 题均有 `skill_id`/`section_id` 对应 KP，但 `status=pending`）。
- 种子与源码数值逐项核对：全部数值答案与参考解一致（Q1 4Ω/36W/8640J；Q6 50Ω/66.7Ω；Q11 0.2/1.2/1.0A；Q13 50A；Q15 2.0A/3A；Q19 15.48MJ；Q20 0.9333h/8.4kWh/€2.69；Q21 W=15.48MJ、ΔT=55K、m=67.3kg；Q22 180000J、70K、146300J、81.3%）。
- V3 中 `visuals` 的 `description` 为 `None`（与种子库里的图注描述不同）；若按 V3 审核页核对 ch23 图示，需要回到源码/种子库补充图注。

### 4.1 待审/缺口清单（按验收“缺答案、漏评或无法渲染的题进入待审”）

| 编号 | 发现 | 证据 | 现状 | 审计建议（不是批准） |
|---|---|---|---|---|
| F1 | 种子自动把所有 22 个 item_version 写成 `status=4`（approved）、`reviewed_by=1`、`review_note='seeded from ch23 source'` | `app/seed.py` L383-408；临时库查询 | 没有“教师待审”状态；与 V3 全部 pending 不一致 | 对需要人工核对的题显式保留待审/人工审核记录；不要把种子自动通过当作教师核准 |
| F2 | 多小问文字题 Q12/Q14/Q16 仍为单个 `short_text`，无分问 rubric/分值/独立评分记录 | `practice.json` 仅 `{"type":"short_text"}`；V3 仅有各 1 条 pending part；`docs/bank-pilot.md` L14/L65；`tests/test_seed_sqlite.py` 只覆盖 Q6/13/21 的 written 补充 | 通用 judge 整题判，可能漏评/粗判 | 需教师决定：拆分 rubric/改 `multi_part`（T30 已有模型）或明确整题判分口径；在决定前归入待审 |
| F3 | Q2 只有概念参考答案，无评分点；且 ch22 Q02 题干重复 | `practice.json`；V3 `ch22-resistance:q62870190` | 通用 judge | 教师确认 heat 的 2 题是否满足“2 道可判分练习”，或补一道 heat 计算练习 |
| F4 | Q5 绘图题已退役但无文字改编版；`item_version.status` 仍为 4 | `app/seed.py`；T28 归档 PRD；V3 `drawing` | 新题池排除，旧版保留 | 教师确认继续隔离；若要文字改编，按 T28 单独审核、重新计门槛 |
| F5 | 中间字段：Q20 `time_h`、Q21 `W`/`delta_T`、Q22 `delta_T` 为题干未要求的过程量 | `practice.json`；`docs/bank-pilot.md` L65 | 全部必填参与等权判分 | 教师决定保留为 scaffolding（并在题面提示）还是改为只判最终量/放宽缺省处理 |
| F6 | Q19/Q21 的 W 容差 500,000 J（约 3.2%）；Q20 费用容差 ±€0.02；Q22 各字段容差 | `practice.json` | 数值判分边界较宽/需确认 | 教师核对舍入与有效数字口径（尤其 Q19 接受 1.5×10⁷J 两位有效数字） |
| F7 | Q6/Q13/Q21 的 written rubric 与同义重复判定依赖 LLM；T29 记录真实模型测试中“环境散热/周围空气散热”曾判为重复 | T29 归档 PRD；“混合题上线前验收”；`llm/mixed_grade.py`/`prompts/feedback/mixed.md` | mixed 判分已实现，但教师审核延期 | 教师逐条确认 rubric 与重复判定口径（Q21 两个原因） |
| F8 | 图示/表格仅静态核对，未做浏览器/手机渲染验收；Q6 的“graph shape”没有 item 级 media 绑定；Q5 电路图在 KP visual 而非题目 media | 临时库 `item_version.media` 全为 `[]`；`visual` 4 行均在 `filament`；`/tmp` 种子库与 assets 校验 | 资产存在、3 个 SVG XML 合法；`_4_svg.html` 包装存在 | 前端/样式负责人在桌面和手机打开 ch23 检查 4 个图、2 张表、公式与题目显示；如 Q6 需要在做题时看到图，补题图关联（需评审） |
| F9 | 重导入覆盖内容行：种子按固定 `item`/`item_version` 主键 upsert，不新增版本；若后续改同一 item 的内容，仍复用 `item_version_id=id` | `app/seed.py` `upsert`/`seed_ch23` L350-408 | 历史 `answer`/`kp_progress` 保留，但内容修订不会自动形成新 `item_version` | 发布前如改题面/答案，应通过新版本流程而不是直接重跑种子；见 §5 |

## 5. “重复导入不覆盖历史作答”核查

代码路径：
- `app/seed.py::ensure_schema` 在版本 ≥2 且表齐全时只调用 `ensure_regrade_schema`，不会重建库；否则才 `DROP` 并重建（旧 M0 schema）。
- `seed_ch23` 只写 `tenant/app_user/subject/chapter/lesson_product/knowledge_point/item/item_version/visual/lesson_block/equation`；不触碰 `answer`、`event`、`kp_progress`、`lesson_session`、`credit_txn`、`student_memory`。
- `api/service.py` 启动时只在 `_db_needs_seed` 为真时 `seed_ch23`，否则仅 `retire_legacy_drawing`。
- 现有自动化测试：`tests/test_seed_sqlite.py::test_seed_counts_and_idempotent` 只断言两次 seed 表行数相同；`test_answer_idempotency_and_duplicate_submission` / `test_answer_same_item_across_lessons_allowed` 测的是作答幂等与跨课保存；**没有测试在已有作答/kp_progress 后再调用 `seed_ch23` 并断言历史保留**（`tests/test_grade.py` 只测 `ensure_schema` 升级不重建 answers）。
- 本次临时库手工验证（`/tmp/t10_reseed_test.sqlite`，未触碰受跟踪数据）：先 seed → 建课次并插入一条 Q1 `answer` → 写入 `kp_progress` 并模拟旧版 Q21 缺少 written → 再次 `seed_ch23`。结果：`answer` 行与内容（`submission_id/submitted/verdict/score/item_version_id`）保留；`kp_progress` 行保留；Q5 仍为 `status=1`；Q21 读取时仍恢复 `written` 规则；但 `answer_spec` 会被种子配置重写（原题内容以种子配置为准），且 `item_version` 被重新写成 `status=4/approved`。

结论：**历史作答与进度在本次手工复现中不被覆盖；但缺少自动化回归测试**，且重导入会覆盖内容行字段/审核状态、不会自动生成新版本号。建议在 T10 收尾前补一条“已有作答后再 seed”的测试并把内容修订/审核状态覆盖风险写入发布边界（本审计未改代码）。

## 6. 已由测试覆盖的内容（只读核对）

- 10 个 KP、22 个 item（8 例题+14 练习）数量与重复 seed 行数稳定；`visual` 4、`equation` 7、`lesson_block` 59。
- 阈值：6 个点 `min_evidence=2/threshold=.75`；filament 退役后 `1/(2/3)`；grid/rcd/formula-sheet 为 explanation_only。
- Q5 退役：新库/旧库修复测试 `test_drawing_retired_for_new_and_existing_databases`；旧答案/原题文本不变。
- answer_spec 结构兼容：14 题答案非空、类型/gradeable/数值字段/tolerance 合法；Q6/Q13/Q21 旧版本读取补充 written 且不改存储，数值全对判 PARTIAL。
- 内容块/公式/visual 数量与基础描述（`test_content_blocks_equations_visuals`）。
- prepare 不泄漏答案/answer_spec/solution_steps。
- 数值/混合/短答判分：`tests/test_mixed_grade.py`、`tests/test_multipart_grade.py`、`tests/test_grade.py`、离线 eval `grading.yaml` 等。
- 未覆盖：每道题的教师审核状态、Q12/Q14/Q16 分问评分、种子重跑保留历史作答的自动断言、浏览器/手机渲染、真实模型 judge 对逐题 rubric 的校准（T18/T29 范畴）。

## 7. 教师审批清单（请 dd 填写；空白待填）

填写说明：在“通过 / 需修改 / 转待审”三列之一标记或留空表示未处理；每行附上“教师结论”与备注。**所有行初始均为空白，审计方未作任何批准。**

### 7.1 原练习（14 题）

| 题目 | 一句话审核重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| Q1 `heat:1` | 数值三字段 R/P/W、容差、是否删/留作为 pilot practice | | | | |
| Q2 `heat:2` | 概念题参考答案与判分口径；是否与 Q1 一起计入 heat 证据 | | | | |
| Q5 `filament:5` | 绘图题继续退役；是否需要文字改编版本 | | | | |
| Q6 `filament:6` | R1/R2 容差；解释 rubric；图 23.2 是否需随题展示 | | | | |
| Q11 `home:11` | 三字段与题干对应；参考解末句不评分是否符合预期 | | | | |
| Q12 `home:12` | 四类小问分问评分/是否转 multi_part；多余参考句是否保留 | | | | |
| Q13 `earth:13` | 50A/容差；earth bonding rubric（排除“仅断开”）；T01 单位边界 | | | | |
| Q14 `earth:14` | 危险 + 完好接地两问的分问评分；是否转 multi_part | | | | |
| Q15 `fuse:15` | 2.0A/3A 字段；参考解额外说明是否需评价 | | | | |
| Q16 `fuse:16` | 两机理 + 一优势的分问评分；是否转 multi_part | | | | |
| Q19 `energy:19` | 15.48MJ 与容差 500k（1.5×10⁷J 两位有效数字）；4.3kWh 同源标记 | | | | |
| Q20 `energy:20` | `time_h` 中间字段是否保留；费用容差 €0.02；pilot practice | | | | |
| Q21 `water:21` | W/ΔT 中间字段；两个原因的 distinct_group 与同义判定；W 容差 | | | | |
| Q22 `water:22` | ΔT 中间字段；四字段容差；效率取 81.3% 口径 | | | | |

### 7.2 例题（8 题）

| 例题 | 一句话审核重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| x1 `ex:heat:1` | 答案/步骤完整；与 Q1 模板相似是否影响“独立验证” | | | | |
| x3 `ex:filament:3` | 两电阻与曲线解释；是否需在图 23.2 旁展示 | | | | |
| x6 `ex:grid:6` | 损耗对比计算与 75% 表述 | | | | |
| x7 `ex:home:7` | 并联电流与断开支路解释 | | | | |
| x8 `ex:earth:8` | 115A 与低阻接地解释 | | | | |
| x9 `ex:fuse:9` | 10A/13A 与题干“最小合适”一致 | | | | |
| x11 `ex:energy:11` | 7.50kWh/€2.25/2.70×10⁷J；与 Q20/Draft C 题族关系 | | | | |
| x12 `ex:water:12` | 125400J/156750J/78.4s 与效率 80% | | | | |

### 7.3 知识点与发布前手动检查

| 检查项 | 审核重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| `heat` | 2 道练习（Q1+Q2，其中 Q2 为概念）是否足够支撑 2/3 门槛证据 | | | | |
| `filament` | Q5 退役后仅 Q6 可判分，`min_evidence=1/threshold=2/3` 是否接受；Q6 含 3 小问 | | | | |
| `grid` | 仅 1 例题、无练习、explanation_only 是否符合预期 | | | | |
| `home` | Q11/Q12 可判分性；Q12 需分问评分 | | | | |
| `earth` | Q13/Q14；Q14 需分问评分 | | | | |
| `fuse` | Q15/Q16；Q16 需分问评分 | | | | |
| `rcd` | 无例题无练习、讲解即通过是否符合预期 | | | | |
| `energy` | Q19/Q20；与 4.3 kWh 同源组及 Q21 的关联 | | | | |
| `water` | Q21/Q22；Q21 两原因同义判定与中间字段 | | | | |
| `formula-sheet` | 非可教工具节，不进进度、无练习 | | | | |
| 重复导入 | 同意“历史作答保留”的现有行为；是否补回归测试；内容修订是否改走新版本 | | | | |
| 图表/页面 | 打开 ch23 桌面+手机检查 4 个图、2 张表、公式布局及题图关联（Figure 23.2 与 Q6） | | | | |

## 8. 审计未能验证的事项

- 未在浏览器/手机上实际打开 `assets/ch23-*` 与复习页，无法确认最终渲染效果、点击放大/交互与布局；仅确认文件存在、3 个 SVG XML 可解析、`_4_svg.html` 包装存在。
- 未运行真实 LLM judge 校验 Q12/Q14/Q16 的判分一致性，也未运行离线 eval（本次为只读内容审计；仓库文档记载最近一次后端套件与离线 eval 通过，但本次未重跑）。
- 未核对 `data/ch23_legacy.sqlite` 内容（按任务要求不触碰）；其历史数据是否保留需另行验证。
- 未逐一验证 `assets/` 中 `.svg` 在移动端点图放大及 html 内嵌缩放样式（属于前端验收）。
