# Teacher prompts

按科目选择 teacher prompt。组合顺序：

```text
system/base.md
→ teachers/<subject>.md
→ explain/strategies/<strategy>.md
→ explain/review_recap.md   # 仅 review_timeout=True
→ context_pack / memory_pack
→ 当前任务
```

规则：

- `system/base.md` 的安全规则优先级最高：不泄漏答案、只讲当前 KP、不整章灌输。
- teacher prompt 只定义“这个科目怎么讲”，不覆盖系统规则。
- strategy prompt 只定义“这一轮用什么讲法”，不重复科目设定。
- 找不到科目时用 `teachers/generic.md`。
- 以后如果某科目需要策略特化，放 `teachers/<subject>/strategies/*.md`，不要改通用 strategy。
