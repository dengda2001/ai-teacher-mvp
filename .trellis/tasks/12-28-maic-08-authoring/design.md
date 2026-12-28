# 设计：批量生成与审核发布

## 流程

`BookBatch` 展开为 chapter jobs，再展开 KP/segment jobs；每个 job 带 `idempotencyKey = sourceHash + contractVersion + scope + revision`。worker 领取租约，写事件和成本，成功后产出候选 revision；审核服务只读候选并记录人、时间和意见。

## 状态与版本

job：`queued|running|retryable|failed|cancelled|done`；revision：`draft|review|approved|published|rolled_back`。发布以指针原子切换，不覆盖旧 revision；局部重生成复制父 revision，仅替换目标 segment 并重新标注受影响覆盖检查。

## 可靠性与成本

数据库唯一键保证幂等；租约过期可重领，重试使用有限指数退避，超过预算/次数进入人工队列。每次 provider 调用记录 slot、模型标识、token/媒体估算、耗时和错误类别，但不记录密钥或完整敏感 prompt。

## 审核门

自动门检查 schema、来源、目标、教学覆盖、公式/关系和导出；人工门确认教材保真、互动可操作性和教学意图。任何 blocker 都阻止发布。回退只改发布指针，不删除证据或候选版本。
