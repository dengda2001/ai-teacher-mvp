# 设计

参考入口　runtime/teaching/nodes.py、runtime/teaching/state.py、infra/sqlite、api/view.py

在现有规划节点接入已校验计划。原子写入与并发复用，固定课次版本。按单元裁剪讲解及 T41 回退上下文。旧快照保持原读法，失败退回兼容版本或顺序阅读。

受 [统一接口](../12-24-teach-t43/design.md) 约束。
