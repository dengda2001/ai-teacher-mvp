# Trellis 任务清点

快照时间：2026-12-24（Asia/Shanghai）。本表只读取 `.trellis/tasks/*/task.json`；`archive/` 下任务单独统计，不修改任务状态。

## 统计

- 非归档任务：50 个（planning 34、in_progress 4、completed 12）。
- 归档任务：31 个，均为 `completed`。
- completed 但未归档：12 个，主要是 12-17/12-18 的基础任务与 12-21 的平台能力任务；它们仍保留在非归档目录，需单独核对是否应归档。
- 旧 `in_progress`：4 个（T1 基础定义、隐藏风险修复、T10、T11）。其中隐藏风险修复与 T10 的实施清单/代码迹象显示已完成大部分工作，但任务状态未收尾；T11 有题库缺口审计记录，尚未证明全部验收条件完成；T1 缺少可核对的实施收尾记录。均标记为“待核查”，不自动改状态。

## 如何接手

当前入口为 [T43 执行交接](../.trellis/tasks/12-24-teach-t43/implement.md)。50 项中有 12 项已完成，余下 38 项含 4 个协调父任务，未完成的叶子任务共 34 项（P0 10、P1 7、P2 7、P3 10）。其中含历史待核查、延期和可选项。状态字段不代表当前有 agent 在运行。执行顺序以[教学任务表](teaching-backlog.md)为准。

## 非归档任务

|任务|目录|状态|优先级|父任务|子任务|链接|
|---|---|---|---|---|---|---|
|T1 基础定义|`12-07-m1a-base`|in_progress|P0|`12-07-m1a-core`|—|[task.json](../.trellis/tasks/12-07-m1a-base/task.json)|
|M1a 教学内核|`12-07-m1a-core`|planning|P0|—|base、graph、shell、eval|[task.json](../.trellis/tasks/12-07-m1a-core/task.json)|
|T7–T9 Eval/可靠性/作品集|`12-07-m1a-eval`|planning|P1|`12-07-m1a-core`|—|[task.json](../.trellis/tasks/12-07-m1a-eval/task.json)|
|T2 Graph 核心|`12-07-m1a-graph`|planning|P0|`12-07-m1a-core`|—|[task.json](../.trellis/tasks/12-07-m1a-graph/task.json)|
|T3–T6 外壳|`12-07-m1a-shell`|planning|P0|`12-07-m1a-core`|—|[task.json](../.trellis/tasks/12-07-m1a-shell/task.json)|
|复习反馈停顿、过期课次结算与 Turn 持久化 schema|`12-17-backend-review-feedback-turn-schema`|completed|P1|—|—|[task.json](../.trellis/tasks/12-17-backend-review-feedback-turn-schema/task.json)|
|清理前端接口契约与交互原型（批1）|`12-17-fix-frontend-api-audit-batch1`|completed|P2|—|—|[task.json](../.trellis/tasks/12-17-fix-frontend-api-audit-batch1/task.json)|
|前端接口契约与原型批2定稿|`12-17-fix-frontend-api-audit-batch2`|completed|P1|—|—|[task.json](../.trellis/tasks/12-17-fix-frontend-api-audit-batch2/task.json)|
|修复教学状态与数据一致性隐患|`12-17-fix-hidden-risks`|in_progress|P2|—|—|[task.json](../.trellis/tasks/12-17-fix-hidden-risks/task.json)|
|实现 API/BFF 适配层|`12-18-api-bff-adapter`|completed|P1|—|—|[task.json](../.trellis/tasks/12-18-api-bff-adapter/task.json)|
|复核残留清理|`12-18-audit-residual-cleanup`|completed|P2|—|—|[task.json](../.trellis/tasks/12-18-audit-residual-cleanup/task.json)|
|学生端前端 v2|`12-18-student-frontend-v2`|completed|P1|—|—|[task.json](../.trellis/tasks/12-18-student-frontend-v2/task.json)|
|BFF 接入真实 LLM 组件与 trace/成本|`12-21-bff-real-llm`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-bff-real-llm/task.json)|
|T7 Eval：案例集与一条命令评测|`12-21-eval-harness`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-eval-harness/task.json)|
|M1a 有界 tool 切片|`12-21-explain-tool-slice`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-explain-tool-slice/task.json)|
|LLM 定价、缓存计费与 cost cap|`12-21-llm-pricing-budget`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-llm-pricing-budget/task.json)|
|T9 作品集收口与真实全章/浏览器联调|`12-21-portfolio-real-run`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-portfolio-real-run/task.json)|
|T8 可靠性演练|`12-21-reliability-drills`|completed|P1|—|—|[task.json](../.trellis/tasks/12-21-reliability-drills/task.json)|
|T10 题目与讲义导入契约|`12-21-teach-t10`|in_progress|P0|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t10/task.json)|
|T11 三个知识点的独立题组|`12-21-teach-t11`|in_progress|P0|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t11/task.json)|
|T13 课前诊断与概念检查|`12-21-teach-t13`|planning|P2|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t13/task.json)|
|T15 定向补救与迁移验证|`12-21-teach-t15`|planning|P1|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t15/task.json)|
|T17 分步解题|`12-21-teach-t17`|planning|P3|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t17/task.json)|
|T18 简答题评分校准|`12-21-teach-t18`|planning|P2|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t18/task.json)|
|T19 教学情境回归|`12-21-teach-t19`|planning|P2|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t19/task.json)|
|T20 小样本试用评估|`12-21-teach-t20`|planning|P1|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t20/task.json)|
|T22 教师复核和干预|`12-21-teach-t22`|planning|P3|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t22/task.json)|
|T23 错题本与间隔复习|`12-21-teach-t23`|planning|P2|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t23/task.json)|
|T24 内容审核与班级薄弱点|`12-21-teach-t24`|planning|P3|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t24/task.json)|
|T26 多人并发与恢复压测|`12-21-teach-t26`|planning|P3|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t26/task.json)|
|T27 试听与付费课时核对|`12-21-teach-t27`|planning|P3|`12-21-teaching-quality`|—|[task.json](../.trellis/tasks/12-21-teach-t27/task.json)|
|单章教学可靠性与学习效果验证|`12-21-teaching-quality`|planning|P0|—|T09、T10、T28、T11、T25、T01、T02、T29、T03–T08、T12、T14–T24、T26、T27|[task.json](../.trellis/tasks/12-21-teaching-quality/task.json)|
|T36 练习缺口识别|`12-22-teach-t36`|planning|P3|—|—|[task.json](../.trellis/tasks/12-22-teach-t36/task.json)|
|T37 AI 自主出题|`12-22-teach-t37`|planning|P3|—|—|[task.json](../.trellis/tasks/12-22-teach-t37/task.json)|
|T38 独立解题与自审|`12-22-teach-t38`|planning|P3|—|—|[task.json](../.trellis/tasks/12-22-teach-t38/task.json)|
|T39 题族去重与教师审核|`12-22-teach-t39`|planning|P3|—|—|[task.json](../.trellis/tasks/12-22-teach-t39/task.json)|
|T40 新题投放与效果验证|`12-22-teach-t40`|planning|P3|—|—|[task.json](../.trellis/tasks/12-22-teach-t40/task.json)|
|T43 教材结构与可复用教学计划|`12-24-teach-t43`|planning|P0|`12-24-teaching-general`|T43.1–T43.4|[task.json](../.trellis/tasks/12-24-teach-t43/task.json)|
|T43.1 教材结构保留与来源定位|`12-24-teach-t43-1`|planning|P0|`12-24-teach-t43`|—|[task.json](../.trellis/tasks/12-24-teach-t43-1/task.json)|
|T43.2 按教材结构生成默认教学计划|`12-24-teach-t43-2`|planning|P0|`12-24-teach-t43`|—|[task.json](../.trellis/tasks/12-24-teach-t43-2/task.json)|
|T43.3 教学图接入与计划版本复用|`12-24-teach-t43-3`|planning|P0|`12-24-teach-t43`|—|[task.json](../.trellis/tasks/12-24-teach-t43-3/task.json)|
|T43.4 复杂内容辅助分组评估（可选）|`12-24-teach-t43-4`|planning|P2|`12-24-teach-t43`|—|[task.json](../.trellis/tasks/12-24-teach-t43-4/task.json)|
|T44 教学策略与理解检查|`12-24-teach-t44`|planning|P1|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t44/task.json)|
|T45 PC 课堂布局与节奏|`12-24-teach-t45`|planning|P1|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t45/task.json)|
|T46 跨学科全章模拟|`12-24-teach-t46`|planning|P1|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t46/task.json)|
|T47 复习笔记与自主回看|`12-24-teach-t47`|planning|P2|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t47/task.json)|
|T48 化学平衡独立验收|`12-24-teach-t48`|planning|P0|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t48/task.json)|
|T49 长度、面积与体积独立验收|`12-24-teach-t49`|planning|P0|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t49/task.json)|
|T50 三科四章综合验收与人工成本评估|`12-24-teach-t50`|planning|P1|`12-24-teaching-general`|—|[task.json](../.trellis/tasks/12-24-teach-t50/task.json)|
|跨学科教材结构与课堂质量|`12-24-teaching-general`|planning|P2|—|T41–T50|[task.json](../.trellis/tasks/12-24-teaching-general/task.json)|

## 旧 in_progress 核查

|任务|已见进展|待核查|
|---|---|---|
|`12-07-m1a-base`（T1）|任务仍为 in_progress；当前实现历史中未找到对应收尾提交或完整验收记录。|核对基础定义是否已被后续 M1a 代码吸收；若已完成，补验证记录后归档，否则恢复实施。|
|`12-17-fix-hidden-risks`|`implement.md` 的 9 项清单均标记完成，包含状态重置、跨课次唯一键、事务、时间盒和回归测试。|用当前测试与 Git 变更核对清单，补 commit/验证记录并归档；不要仅凭勾选改变状态。|
|`12-21-teach-t10`|导入审核、自动通过/待审队列、来源与报告等实现已在代码和 T10 文档中出现。|核对 PRD 中 ch23 人工验收框、重复导入/旧库迁移和当前测试结果；完成后补收尾提交并归档。|
|`12-21-teach-t11`|已有 T11 题库缺口审计提交（`41bd4b5`），说明部分题组与独立验证仍有缺口。|逐知识点核对库存、同源变式、独立验证和延迟复测；未补齐前保持 in_progress。|

## 归档目录

归档任务共 31 个，目录位于 `.trellis/tasks/archive/2026-12/`，task.json 状态均为 `completed`。归档包括：bootstrap/guidelines、m1-loop、followup-return、practice-hint、T01–T02、T03–T09、T12、T14、T16、T21、T25、T28–T35、explain-pace、explain-polish、teacher-workbench、T41、T42。具体历史文件以归档目录中的 task.json 为准。
