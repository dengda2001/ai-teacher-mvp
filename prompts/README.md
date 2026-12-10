# Prompts

所有 LLM prompt 统一放在这个目录，不散落在 `runtime/teaching/nodes.py` 或 `edges.py` 里。

建议结构：

```text
prompts/
├── system/          # 角色、教学原则、输出 schema
├── explain/         # 讲解模板
│   └── strategies/  # default / worked_example / step_by_step ...
├── followup/        # 学生追问
├── feedback/        # 判分后的反馈
└── eval/            # judge / rubric prompt
```

规则：

- 节点只引用 prompt 文件，不内联长 prompt。
- prompt 文件名和 `strategy` / `purpose` 对应，例如 `explain/strategies/worked_example.md`。
- 改 prompt 时保留可追溯的版本；不要把答案/完整解法写进 before_answer 的 prompt。
