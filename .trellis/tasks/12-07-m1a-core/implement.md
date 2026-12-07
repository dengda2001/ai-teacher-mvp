# Implement — M1a 教学内核

## 顺序

1. T1 基础定义（Claude）
2. T2 graph 核心（dd）— 与 T3/T4/T5 并行
3. T3 seed/import（Claude）
4. T4 LLM Gateway/tools/obs（Claude）
5. T5 API/BFF（Claude）
6. T6 前端（Claude）
7. T7 eval（Claude + dd）
8. T8 可靠性（Claude + dd）
9. T9 作品集（Claude）

## 子任务门禁

- T1：类型/签名可 import；字段中文注释；无节点逻辑。
- T2：走通 ≥3 KP；4 个转移测试；resume；dd 能讲清每步。
- T3：seed 计数；按 KP 阈值可达；多值 answer_spec；`item_version` approved/current。
- T4：3 层 gateway；4 类失败测试。
- T5：API 冒烟；session/step/resume/state/hint/trace。
- T6：Playwright 跑通“回顾→讲解→例题→练习→反馈→追问→下一 KP”。
- T7：一条命令出 pass rate/成本/延迟；基线冻结。
- T8：kill→resume、timeout→fallback、cost cap 三个数字。
- T9：公开 repo + README 数字 + 3 分钟录屏 + 一页报告。

## 砍线

Docker → context 压缩 → tool 切片（挪 M2）→ 部分 eval case。不砍 eval、trace/gateway、multi-value numeric、memory v0、END spike。

## DoD

见 `docs/m1a-task-plan.md` 与父任务 PRD 验收标准。
