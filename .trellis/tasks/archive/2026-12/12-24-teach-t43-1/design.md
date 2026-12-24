# 设计

参考入口　app/ch23_source.py、app/question_bank.py、app/course_import.py、app/seed.py、infra/sqlite/repos.py

先追踪 HTML → 导出物 → 审核快照 → 课程库 → 讲解上下文。区分专用与通用来源。兼容现有 payload，新增结构可旁路读取。原文缺失或摘要不匹配时明确降级，不能凭扁平文本伪造 DOM。

受 [统一接口](../12-24-teach-t43/design.md) 约束。
