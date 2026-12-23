# T11 · 三个知识点独立题组缺口报告与教师审核清单

日期：2026-12-23 · 分支：`feat/m1a-data-llm` · 性质：只读内容审计，不是教师批准记录。

本文件只列现状、缺口、审计发现和待教师填写的事项；**未批准任何题目或草稿，未新建题目/答案规格/评测，未修改生产代码、测试或数据，未改动 `data/ch23_legacy.sqlite` / `.idea/`，未勾选 PRD 验收框**。

审计依据：`docs/bank-pilot.md`、`docs/question-bank.md`、`docs/teaching-diagnosis.md`、`docs/teaching-backlog.md`、`app/seed.py`、`data/rules/{practice,constraints,parts}.json`、`tests/test_seed_sqlite.py`、`data/source/ch23.html`；本地 V3 快照 `data/bank-review-v3/review.sqlite`（只读查询，ch23 章节哈希与源码一致）；临时种子库 `/tmp/t10_audit.sqlite`。跨章候选（ch19/ch21/ch22）只来自 V3 快照交叉核对，仓库中没有这些章节的源 HTML 可逐字复核。

## 1. 总览与当前状态

| 项目 | 现状 | 结论 |
|---|---|---|
| 目标知识点 | 3 个：电热与功率（ch23 `heat`）、家庭电路（ch23 `home`）、电能费用（ch23 `energy`） | 已选定（见 `docs/teaching-diagnosis.md` L39） |
| 教材例题 | ch23 8 个例题中与三点相关的：`x2`（heat，20Ω/2A/3min 求 V/P/W）、`x12`（home，水壶+加热器并联）、`x25`（energy，2.0kW 45min/天×5天 €0.30/kWh） | 存在，非“独立验证题” |
| 试点练习 | `constraints.json` 标 `role: pilot_practice` 的 3 题：`heat:1`（Q1）、`home:11`（Q11）、`energy:20`（Q20） | 仅标记试点，**无教师核准记录**（种子自动写 `status=4` 不是教师核准；V3 全部 `pending`） |
| 即时迁移草稿 | Draft A / B / C 仅存在于 `docs/bank-pilot.md` 的 Markdown 提案，无生产 ID、无 item/item_version、无结构化 `answer_spec` | 全部待教师审核 |
| 教师核准记录 | 全部仓库与本地快照中 **0 条**教师批准记录；V3 ch23 candidate 14 条、worked_example 8 条全为 `status=pending` | 三个目标均未达到“至少一组教师核准的练习” |
| 不同题干独立验证题 | 三个 Draft 均为提案且待审；教材练习题不能充当独立验证题 | 三个目标均无已核准的独立验证题 |
| 前测 | 无课前前测题组；`docs/bank-pilot.md` L13-15 只列了诊断/前置候选（Q02/ch22 Q02、ch21 parallel:6A、Q19） | 全部缺失 |
| 补救题 | 未预留/未标记补救专用题 | 全部缺失 |
| 24 小时延迟复测 | 无；“Reserve separate 24-hour and 7-day forms”仅写在 `docs/bank-pilot.md` L17 | 全部缺失 |
| 7 天延迟复测 | 无 | 全部缺失 |
| 同源/暴露族 | `constraints.json` 仅标 `exposure_family: kwh-4.3` 给 `energy:19`、`water:21`、`ch21 power:4B`；其他题族未结构化标记 | 不完整；需补记或由教师确认 |
| 每项元数据 | 实时种子 `item.skill_tags="[]"`、`difficulty=NULL`；`source_refs` 只有 path/anchor/kind/number，无源文件 SHA；无 prior exposure/hints/worked-solution visibility 字段 | 不满足 T11 元数据要求 |
| 试点 evals | `evals/cases/*.yaml` 中无三个 Draft、无前测/延迟复测案例；仅通用 `heat_first_correct_asks_second_practice` 等图流程案例 | 试点评测缺失 |
| 内容包/题目版本 | `data/pilots/` 只有 `financial-maths.json`；无 ch23 试点 plan/内容包 | 缺失 |
| 迁移结论 | 三个目标均未补齐“教师核准练习 + 不同题干独立验证题”，且延迟复测未建立 | **三目标当前都不得宣称迁移通过** |

## 2. 三个目标逐点现状

### 2.1 电热与功率（Heat / `heat`）

| 环节 | 现有内容 | 证据/位置 | 状态与缺口 |
|---|---|---|---|
| 诊断/前置 | ch23 Q02 `heat:2` “Explain what is meant by resistance” | `ch23.html` L51；`practice.json`；V3 `ch23...:heat:2`；ch22 Q02 题干重复（V3 `ch22-resistance:q62870190`） | 只检查电阻定义，不是电热计算诊断；Q02 与 ch22 同题，不能互作独立证据 |
| 示范 | 例题 x1（V3 导出 ID `x2`）：20Ω、2.0A、3.0min → V=40V、P=80W、W=14400J | `ch23.html` L50；`ex:heat:1`；`docs/bank-pilot.md` L13 | 已存在；单工作点 R/P/W 模板 |
| 练习 | Q1 `heat:1`（12V、3.0A、4.0min → R=4Ω、P=36W、W=8640J，numeric 3 字段）；Q2 `heat:2`（概念 short_text） | `ch23.html` L51；`practice.json`；`constraints.json` `pilot_practice`；种子 id 9/10 | Q1 待教师核准；Q2 只有概念无分问 rubric；无其他 heat 计算练习 |
| 另外可核对的未见题 | ch21 `power:4A`（24W、12V 求电流、5min 能量、定义 watt）；ch19 `current:1`（0.5A、3min、12V 求 charge 与电能） | V3 只读查询（`ch21...:power:4A`、`ch19-potential-difference:current:1`） | 只是候选，未纳入 ch23 内容包；`docs/bank-pilot.md` 说可作为单独 energy transfer 检查；与 x2/Q1 同为 12V/分钟级情境，需标相关题族 |
| 独立迁移草稿 | Draft A：24V 恒定，2.0A×90s 后 1.0A×2.5min，求两段功率与总热量 | `docs/bank-pilot.md` L19-31 | 待审；**缺少电阻维度的证据**（文档自己指出）；无 item/version/answer_spec |
| 独立性检查 | 文档：Q1 单工作点，Draft A 需合并两个时间段；若把初功率乘总时长需追问什么量变化 | `docs/bank-pilot.md` L31 | 独立性论证方向合理，但教师尚未确认；与 x2/Q1 仍属同公式链题族 |
| 同源/暴露 | 未登记结构化 `exposure_family` | `constraints.json` 无 heat 族 | 缺：x2/Q1/Draft A 须标为相关题族；ch21 power:4A、ch19 current:1 的相关性待确认 |
| 前测/补救/延迟 | 无 | — | 缺前测、补救、24h、7d |

### 2.2 家庭电路（Home circuits / `home`）

| 环节 | 现有内容 | 证据/位置 | 状态与缺口 |
|---|---|---|---|
| 诊断/前置 | ch21 `parallel:6A`：三个相同灯泡并接 12V 理想电源，每灯 0.25A，求电压/功率/电流（V3 题面） | V3 `ch21-potential-difference-and-electromotive-force:parallel:6A` | 考并联共同电压与功率，未考支路断开；未纳入 ch23 内容包；与 Draft B 同为“12V 三支路”框架，需标相关题族 |
| 示范 | 例题 x7（V3 `x12`）：2.30kW 水壶与 1.15kW 加热器并联 230V，求各电流、总电流，水壶开关断开后发生什么（10A/5A/15A→5A） | `ch23.html` L170；`ex:home:7`；`docs/bank-pilot.md` L14 | 已存在 |
| 练习 | Q11 `home:11`：六盏 46W 并联 230V，求每灯电流、总电流、一灯开路后的总电流（0.20/1.20/1.00A，numeric 3 字段）；Q12 `home:12`：电表/配电箱功能、三线颜色、单极开关位置（多小问 short_text） | `ch23.html` L171；`practice.json`；`constraints.json` `pilot_practice`；种子 id 13/14 | Q11 待教师核准；Q12 无分问评分（需把设备功能、线色、开关位置分开评）；Q12 主要考 wiring knowledge，不考支路电流 |
| 独立迁移草稿 | Draft B：12V 理想电源，三条独立并联支路 6W/12W/18W 额定；总电流 3.0A→1.5A 时恰有一支路开路；判断哪灯坏、其余灯电流是否变化（假设电阻恒定） | `docs/bank-pilot.md` L33-45 | 待审；物理数值正确；无 item/version/answer_spec |
| 独立性检查 | 文档：Q11 预测相同灯泡断一灯后的总电流；Draft B 要求从总电流变化反推哪条不等支路断开 | `docs/bank-pilot.md` L45 | 题干结构不同，但同属并联支路故障题族，且与 ch21 parallel:6A 共用 12V 三支路框架，教师需判独立性与同源标记 |
| 同源/暴露 | 未登记结构化 `exposure_family` | `constraints.json` 无 home 族 | 缺：x12/Q11/Q12/Draft B 及 ch21 parallel:6A 的相关性标记 |
| 前测/补救/延迟 | 无 | — | 缺前测、补救、24h、7d |

### 2.3 电能费用（Energy cost / `energy`）

| 环节 | 现有内容 | 证据/位置 | 状态与缺口 |
|---|---|---|---|
| 诊断/前置 | Q19 `energy:19`：4.3 kWh → J（15.48MJ）；ch21 `power:4B`：4.3 kWh → J 两位有效数字 | `ch23.html` L191；V3 `ch23...:energy:19` 与 `ch21...:power:4B`；`constraints.json` `exposure_family: kwh-4.3` | 仅检查 kWh→J 换算，不是费用计算；4.3 kWh 族共享同一数值 |
| 示范 | 例题 x11（V3 `x25`）：2.0kW 45min/天×5天、€0.30/kWh，求能量与费用，并给焦耳（7.50kWh、€2.25、2.70×10⁷J） | `ch23.html` L190；`ex:energy:11`；`docs/bank-pilot.md` L15 | 已存在；与 Q20/Draft C 同为费用-时间关系题族 |
| 练习 | Q20 `energy:20`：9.0kW 淋浴 8min/天×7天、€0.32/kWh，求能量与费用（0.9333h、8.40kWh、€2.69，numeric 3 字段，含中间字段 `time_h`）；Q21 `water:21` 第一步也用 4.3 kWh→J | `ch23.html` L191/L196；`practice.json`；`constraints.json` `pilot_practice` + `kwh-4.3`；种子 id 20/21 | Q20 待教师核准；Q20 中间字段与费用容差需确认；Q19/Q21/ch21 power:4B 不能互作独立验证 |
| 独立迁移草稿 | Draft C：1.5kW 电器 8 天每天相同分钟数，电费 €1.80、€0.30/kWh（忽略其他费用）；求总能量、每天运行分钟数、电价涨到 €0.35/kWh 时新总费用 | `docs/bank-pilot.md` L47-59 | 待审；算术正确；无 item/version/answer_spec；与 x25 共用 €0.30/kWh 和“每天分钟×天数”结构，教师需判独立性 |
| 独立性检查 | 文档：Q20 从用量求费用，Draft C 反向从账单求时间并比较电价；看过此账单或等价 worked solution 的学生需新题 | `docs/bank-pilot.md` L59 | 关系正向/反向不同；但需排除 4.3kWh 族并确认与 x25/Q20 非同源变式 |
| 同源/暴露 | `constraints.json` 仅标 `kwh-4.3`：Q19、Q21、ch21 power:4B | `constraints.json` L17-29；`docs/bank-pilot.md` L15 | Q20/x25/Draft C 的题族关系未登记；4.3 kWh 族已明确不可互作独立验证 |
| 前测/补救/延迟 | 无 | — | 缺前测、补救、24h、7d |

## 3. Draft A/B/C 完整性与正确性核查（提案层面；未批准）

| 草稿 | 题干清晰度 | 答案运算/物理一致性 | 建议分值合计 | 完整性与潜在问题 | 与现有题的重叠/独立性 |
|---|---|---|---|---|---|
| Draft A · Two power settings | 清楚：24V 恒定、2.0A×90s 后 1.0A×2.5min；要求两段功率、总热量并展示两段贡献 | 正确：P1=24×2=48W，P2=24×1=24W；t2=150s；E1=48×90=4320J，E2=24×150=3600J，总 7920J=7.92kJ | 列出 5 个 1 分点，合计 **5** | 1) **未考电阻**，不能单独覆盖“从电测量推导功率和能量”的完整目标（文档已承认需另补电阻证据）；2) 第 1 分同时涵盖 48W 和 24W 两个结果，部分错时给分口径未定；3) 应明确接受 P=I²R 等通过 R=V/I 的等价解法（R 分别为 12Ω、24Ω）；4) 应明确接受 J/kJ；5) 未写单位/有效数字扣分规则 | Q1/x2 都是单工作点，Draft A 合并两个时间段、无电阻步；结构不同但同公式链，建议标为相关题族；ch21 power:4A、ch19 current:1 只能作为补充电阻/能量证据，不能直接混作同一独立检查 |
| Draft B · Infer a failed branch | 清楚：12V 理想电源、三条独立并联支路、6W/12W/18W 额定、总电流 3.0→1.5A、恰有一支路开路、假设电阻恒定；要求识别坏灯并说明其余灯电流是否变化 | 正确：R=V²/P→24Ω/12Ω/8Ω，支路电流 0.5A/1.0A/1.5A，总 3.0A；减少 1.5A→功率 12×1.5=18W→18W 支路；剩余 0.5+1.0=1.5A；其余灯两端仍 12V、电阻不变故电流不变 | 列出 5 个 1 分点，合计 **5** | 1) 第 1 分“识别各支路 12V”与第 4 分“核对其余支路电流”有评分点重叠，教师需定防重复给分；2) 第 4 分把“识别 18W 支路”和“校验 0.5A+1.0A”合并，需明确部分完成如何给分；3) 第 5 分解释不能从数值正确自动推断（符合 `docs/bank-pilot.md` L63 审核门）；4) 需说明“额定 6/12/18W at 12V + 电阻恒定”这一模型假设（题干已写“Assume constant resistance”）；5) 接受先算三支路电流或先求等效电阻的方法 | Q11 用六盏相同灯、给电流求总电流；Draft B 反向从总电流变化识别不等支路，题干不同；**但 ch21 parallel:6A 也是 12V 三条并联支路**，若作为前测使用需标相关题族并避免暴露题干框架；x12/Q11 同属并联/断开支路概念 |
| Draft C · Recover operating time from a bill | 清楚：1.5kW、8 天、每天相同分钟数、总电费 €1.80、€0.30/kWh、忽略其他费用；求总能量、每天分钟数、€0.35/kWh 新总费用 | 正确：€1.80/€0.30=6kWh；6/1.5=4h 总；/8=0.5h/天=30min/天；6×€0.35=€2.10 | 列出 5 个 1 分点，合计 **5** | 1) **第 3 分（0.5h/天）与第 4 分（30min/天）是同一换算，存在重复计分**，建议合并为 1 分或明确第 4 分只奖单位换算；2) 第 2 分（4h 总时长）可被直接法（6kWh/8天=0.75kWh/天 → /1.5kW=0.5h）跳过，需写清 follow-through/等价方法给分；3) 明确货币单位/四舍五入（€2.10 精确）；4) 与 x25 同为 €0.30/kWh 且都是“每天分钟×天数”结构，教师需判断是否算同源/需改价 | Q20 正向量→费用，Draft C 反向账单→时间→新费用；与 4.3kWh 族（Q19/Q21/ch21 power:4B）不共享数据；但 **x25 例题先展示，且 €0.30/kWh 与 x25 相同**，需标相关题干并确认是否满足“新鲜问题” |

## 4. 元数据与同源/暴露缺口

T11 要求记录：源版本、目标技能、相关题干、先前暴露、提示、是否可见 worked solution；同源变式标记；按前测、示范、练习、补救、独立验证、延迟复测分配题。

| 对象 | 源版本 | 目标技能 | 相关题干/暴露族 | 先前暴露（学生层） | 提示 | worked solution 可见性 | 教学阶段/用途 | 核准状态 |
|---|---|---|---|---|---|---|---|---|
| 例题 x2 / x12 / x25 | 实时种子 `source_refs` 只有源码路径、anchor、kind、number；无源 SHA（V3 章节有 SHA，但未写入 item） | `item.skill_tags="[]"`，仅靠 KP 归属 | 未见结构化标记（文档口头描述） | 未逐生记录已看例题/练习/复习/测试史 | 运行时 LLM 生成，无逐题预置 | 流程中示范先于练习展示（x2→Q1、x12→Q11、x25→Q20）；未在 item 元数据记录 | `purpose=0` 例题；无前测/延迟用途字段 | 种子自动 `status=4`，非教师核准 |
| Q1 `heat:1` / Q11 `home:11` / Q20 `energy:20` | 同上，无 SHA | `skill_tags="[]"`；`difficulty=NULL` | 仅 `constraints.json` `role: pilot_practice`；Q20 无 exposure 标记；Q1/Q11 无 exposure 标记 | 只有 `answer`/`kp_progress` 间接历史，无“是否曾见同族题/参考答案”投影 | 运行时生成，未见逐题 hint 设计/可见性规则 | 例题答案在练习前可能已展示，未记录 | 仅 `purpose=1` 练习；无前测/补救/延迟分配 | 种子自动 status4；教师核准 0 条 |
| Q19 `energy:19` / Q21 `water:21` / ch21 `power:4B` | V3 无逐题源 SHA 字段（章级 SHA）；实时仅 Q19/Q21 入库 | Q19/Q21 归 energy/water；ch21 仅在 V3 | `constraints.json` `exposure_family: kwh-4.3`（3 条均标） | 未记录 | 同 | Q21 为练习；Q19 为练习；ch21 为候选 | Q19/Q21 练习；ch21 未入库 | 均未教师核准；V3 pending |
| Draft A/B/C | 仅 Markdown；无章节源版本绑定 | 仅文字目标，无 skill ID | 文档列出 Q1/x2、Q11/ch21、Q20/x25/4.3kWh 关系；未结构化 | 草稿无学生暴露记录 | 无提示设计/可见性规则 | 学生是否见过相关 worked solution 需按学习者记录判断，未实现 | 仅声明“即时迁移检查” | 无生产 ID、无 item_version、pending |
| ch19 `current:1`、ch21 `power:4A`、ch21 `parallel:6A`、ch22 Q02 | 仅 V3 章级 SHA + payload；未入库 ch23 内容包 | V3 建议 skill 待审 | 与三点目标有部分重叠，需登记相关题干 | 无 | 无 | — | 未分配阶段 | V3 pending |

补充：实时数据库中没有任何同源/暴露族表或字段；`constraints.json` 只被离线审核库 (`app/bank_links.py` / `app/bank_review.py`) 读取（`docs/question-bank.md` L59 也说明 “These are review constraints only. No live selector reads this snapshot.”）。实时 `data/ch23.sqlite`/临时种子库的 `item.skill_tags` 全为 `"[]"`，`item.difficulty` 为 `NULL`；`item_version.source_refs`/`provenance` 无 SHA-256。

## 5. 逐点缺口矩阵

图例：**缺** = 无内容/无记录；**待审** = 有候选但无教师核准；**部分** = 有教材内容但不满足独立/元数据要求。

| 目标 | 教师核准练习组 | 不同题干独立验证题 | 前测 | 补救题 | 24 小时延迟 | 7 天延迟 | 每项元数据完整 | 试点 eval |
|---|---|---|---|---|---|---|---|---|
| 电热与功率 `heat` | **待审**：Q1 为 `pilot_practice`；Q2 概念题且与 ch22 重复 | **待审/缺**：Draft A 未审且缺电阻；ch21 power:4A、ch19 current:1 未纳入 | **缺** | **缺** | **缺** | **缺** | **缺**：源 SHA、skill_tags、difficulty、暴露族、hint/worked visibility、核准记录缺失；Q1/Q2 分问未核 | **缺** |
| 家庭电路 `home` | **待审**：Q11 为 `pilot_practice`；Q12 需分问评分 | **待审**：Draft B 未审；与 ch21 parallel:6A 同 12V 三支路框架；与 Q11/x12 属同族概念 | **缺** | **缺** | **缺** | **缺** | **缺**：Q12 无分问 rubric；其余同上；相关题族未结构化 | **缺** |
| 电能费用 `energy` | **待审**：Q20 为 `pilot_practice`；中间字段/容差待确认 | **待审**：Draft C 未审；与 x25 共用 €0.30/kWh 结构；4.3kWh 族 Q19/Q21/ch21 power:4B 明确不可互作独立验证 | **缺** | **缺** | **缺** | **缺** | **缺**：4.3kWh 族已标（仅审核层），Q20/x25/Draft C 题族未标；其余同上 | **缺** |

**验收判断：** T11 的验收条件“逐点列缺口；每点至少有一组教师核准的练习和不同题干独立验证题，未补齐的点禁止宣称迁移通过”目前 **三点全部未补齐**。此外，即使补齐即时题，也仍缺前测与 24h/7d 延迟表格，不能作保持/迁移结论。

## 6. 已由现有代码/测试覆盖的内容（只读核对）

- 教材内容与数量：ch23 9 个可教点、8 例题、14 原练习、Q5 退役、阈值与 explanation_only（`tests/test_seed_sqlite.py`）。
- 旧混合题（Q6/Q13/Q21）补充 rubric、数值 + 文字权重（各 1 单元）、空白文字 0 分、judge 不可用/异常→`needs_judge`（`llm/mixed_grade.py`、`tests/test_mixed_grade.py`、`tests/test_seed_sqlite.py`）。
- 通用 `short_text` judge 与 `multi_part` 判分基础（`tests/test_multipart_*`、`evals/cases/grading.yaml`）；T30–T35 已有跨学科 `multi_part` 模型，但 ch23 种子仍用旧 numeric+written/short_text 格式。
- Q21 同组重复判定：精确规范化重复代码扣分 + 语义重复靠 LLM prompt；T29 记录真实模型测试中“环境散热/周围空气散热”曾被判重复。
- 三目标试点本身：**没有被任何测试或 eval 案例直接覆盖**（Draft A/B/C 不在数据/测试中，pilot practice 只有 `constraints.json` 审核标记）。

## 7. 教师审核与下一步事项清单（请 dd 填写；空白待填）

填写说明：在“通过 / 需修改 / 转待审”三列之一标记或留空表示未处理；初值全部空白。审计方未作批准，也未新增任何题目或评分规格。

### 7.1 目标与教材题

| 事项 | 审核/决定重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| 三目标定义 | 明确 heat 是否要求含电阻；home 是否包含 Q12 wiring knowledge；energy 是否也要求 kWh→J 换算 | | | | |
| Q1 `heat:1` | 核准为 heat 练习；确认 3 字段/tolerance 与是否把 Q2 一并计入练习 | | | | |
| Q2 `heat:2` | 概念题是否计入 heat 练习证据；与 ch22 Q02 重复的处理 | | | | |
| Q11 `home:11` | 核准为 home 练习；确认三字段与参考解末句不评分 | | | | |
| Q12 `home:12` | 是否纳入 home 目标；若纳入，按设备功能/线色/开关位置拆 rubric 或 `multi_part` | | | | |
| Q20 `energy:20` | 核准为 energy 练习；确认 `time_h` 中间字段与 ±€0.02 容差 | | | | |
| Q19/Q21/ch21 power:4B | 确认 `kwh-4.3` 同源组不互作独立验证；Q21 第一问与 energy 目标的关系 | | | | |

### 7.2 三个迁移草稿与下一批题

| 事项 | 审核/决定重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| Draft A | 物理/算分核对（48/24W、4320/3600J、7920J）；接受等价方法与 kJ；明确电阻缺口另补何题 | | | | |
| draft A 补充电阻证据 | 是否采用 ch21 power:4A / ch19 current:1 或另写新题；核准前不得宣称完整 heat 迁移 | | | | |
| Draft B | 物理/算分核对（0.5/1.0/1.5A、18W、其余不变）；合并/拆分重叠评分点；确认与 ch21 parallel:6A、Q11/x12 的独立性及同源标记 | | | | |
| Draft C | 算分核对（6kWh/4h/0.5h/30min/€2.10）；合并 0.5h 与 30min 重复计分；确认与 x25/Q20 及 €0.30/kWh 的相关题族 | | | | |
| Draft A/B/C 版本化 | 是否落为结构化 item/answer_spec（建议采用 T30 `multi_part` 或现有 numeric+written 规则）、分配生产 ID、绑定源版本与审核状态 | | | | |
| 跨章候选 | 是否核准 ch19 current:1、ch21 power:4A、ch21 parallel:6A、ch21 power:4B、ch22 Q02 进入 ch23 试点内容包/作为诊断 | | | | |

### 7.3 前测、补救、延迟复测与元数据

| 事项 | 审核/决定重点（建议） | 通过 | 需修改 | 转待审 | 教师结论/备注（留空） |
|---|---|---|---|---|---|
| heat 前测题 | 需另选未见、等难、不同题干；不能与 x2/Q1/ch21 power:4A/ch19 current:1 共数据 | | | | |
| home 前测题 | 需另选；避免 ch21 parallel:6A（12V 三支路）与 Draft B 同框架污染 | | | | |
| energy 前测题 | 需另选；不能复用 4.3 kWh 族或 x25/Q20/Draft C 数据 | | | | |
| 补救题（三点） | 各目标至少预留与练习题族分开、可用于提示后补救的题 | | | | |
| 24 小时延迟复测（三点） | 需独立新题/变式，明确不得使用已见题；标注来源与同源关系 | | | | |
| 7 天延迟复测（三点） | 同上；与 24h 表也需区分题面 | | | | |
| 元数据要求 | 明确每项必填：源版本（建议源文件 SHA + 定位）、目标技能、相关题干/同源族、先前暴露、hints、worked solution 可见性、教学阶段、审核人/时间；以及存放位置（item/item_version/内容包/审核库） | | | | |
| 同源标记补全 | 给 x2/Q1/Draft A、x12/Q11/Q12/Draft B、x25/Q20/Draft C 及跨章候选补结构化 `exposure_family`/related-stem 标记 | | | | |
| 试点 evals | 为三目标补充前测/练习/独立验证/延迟验证的离线或试估脚本与统计口径 | | | | |
| 迁移宣称 | 在三目标的“教师核准练习 + 独立题 + 延迟表”补齐前，正式禁止宣称迁移通过 | | | | |

## 8. 审计未能验证的事项

- 未核对 ch19/ch21/ch22 的原始章节 HTML（仓库只含 ch23 源），跨章候选仅依据本地 V3 快照的题干/技能建议/约束；未确认其答案正确性或源版本新鲜度。
- 未做真实模型 judge 校准（Draft 或 ch23 written rubric）；未做学生试测/延迟复测实验。
- 未验证 `data/bank-review-v3` 之外是否还有未入库的教师批准记录；在仓库、V3/V2及媒体快照查询中 ch23 审核状态均为 `pending`，无批准记录。
- 未验证 `data/ch23.sqlite`（受跟踪）与 `data/ch23_legacy.sqlite`（任务禁止触碰）中的现有作答/历史；本报告的实时状态来自 `/tmp/t10_audit.sqlite` 临时库。
- 未运行完整测试套件或离线 eval（只读审计）；文档记载的“后端 353/383/395/403 项、离线 33 项”仅作为背景引用，未在本次重跑。
