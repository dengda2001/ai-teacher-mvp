# 讲解完整性与降级设计

入口　runtime/teaching/nodes.py、llm/teacher.py、api/dev_components.py、Timeline.tsx

普通讲解与追问直接回答，设问在段内闭合。只有注册过的作答阶段允许等待回答。术语首次双语，后续按上下文复用。

T41 在讲解提交前检查完整性，流式中断标记未完成，同一条记录替换，避免拼接重复答案。
