# 接手顺序

从 [任务交接表](../../../docs/teaching-backlog.md) 和 [库存快照](../../../docs/task-inventory.md) 入手。T41、T42、T43.1–T43.3 已归档。父任务只协调，不要一次性实现所有子项。

1. [T43.1](../archive/2026-12/12-24-teach-t43-1/prd.md) 先冻结开发样本的输入和现状，交付来源单元与诊断。
2. [T43.2](../archive/2026-12/12-24-teach-t43-2/prd.md) 消费上一项输出，交付独立可测的分组器和校验器。
3. [T43.3](../archive/2026-12/12-24-teach-t43-3/prd.md) 接入运行时、版本与恢复。此处为 P0 开发完成点。
4. 同一提交、同一配置依次完成 T48、T49 首验。先冻结两份结果再修复，避免第二份受第一份调优影响。两项保留至 P1 复测再归档。
5. [T43.4](../12-24-teach-t43-4/prd.md) 是可选评估。若无充分证据，记录暂缓，勿因该项阻塞首验或 T44、T45。父任务如需等待子项归档，可保留协调状态。

## 每个子项的工作约定

读 AGENTS.md、对应 prd/design/implement、.trellis/workflow.md 和适用规范。先核对 git status 与 task.py current，仅 start 本次子项。开发用 GPT-6.3 Astra low，开发方设计测试、分析失败；命令执行、PC 验收和收尾交 GPT-5.6 Luna medium。开工前查看五小时及周额度，预留返工与推送空间，不够则停在上个完整提交。

按子任务定向测试后执行 .venv/bin/python -m unittest discover -s tests 和 docs/eval.md 离线评测。若改前端则在 frontend 执行 npm run lint、npm run build 和 PC 检查。跳过用例、缺失快照、真实模型未调用须明确记录。隔离临时库，禁止重建学生库。每项验收后立即提交、Trellis 收尾、修正归档引用、推送并核对远端。保留无关工作区改动。
