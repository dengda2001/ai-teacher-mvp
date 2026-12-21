# Prompts

所有 LLM prompt 统一放在这个目录，不散落在 `runtime/teaching/nodes.py` 或 `edges.py` 里。

建议结构：

```text
prompts/
├── system/          # 角色、教学原则、输出 schema
├── teachers/        # 科目讲解思路：physics/chemistry/biology/maths/generic
├── explain/         # 讲解模板
│   ├── plan.md      # 把 KP 拆成 1–4 段
│   ├── tools.md     # M1a 有界 tool 切片策略（lookup_formula，仅启用时加载）
│   ├── strategies/  # default / worked_example / step_by_step ...
│   └── review_recap.md
├── followup/        # 学生追问（base.md + 科目 teacher）
├── hint/            # 练习题分级提示（base.md）
├── feedback/        # 判分后的反馈
└── eval/            # judge / rubric prompt
```

组合顺序：

```text
system/base.md
→ teachers/<subject>.md
→ explain/strategies/<strategy>.md
→ explain/review_recap.md   # 仅 review_timeout=True
→ context / memory / task

# 换：hint
system/base.md
→ teachers/<subject>.md
→ hint/base.md
→ item / solution_steps / context / task
```

规则：

- 节点只引用 prompt 文件，不内联长 prompt。
- teacher prompt 只定义“这个科目怎么讲”；strategy prompt 只定义“这一轮用什么讲法”。
- system 的安全规则优先级最高：不泄漏答案、只讲当前 KP。
- 找不到科目用 `teachers/generic.md`；需要科目特化策略时放 `teachers/<subject>/strategies/*.md`。
