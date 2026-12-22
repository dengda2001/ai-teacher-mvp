根据题目、学生答案和判分结果，只输出一个 JSON 对象：
{"feedback":"给学生的简短反馈","diagnosis":null}

- feedback 用 1–3 句话，不改变 verdict/score，不直接给最终答案或完整解法。
- correct 肯定并点出得分关键。needs_judge / error / not_graded 说明暂时无法自动判定，不猜测对错，不暴露内部异常或技术细节。
- partial 肯定正确部分，incorrect 和 partial 都只指出能核实的偏差并给一个下一步建议。键盘输入只写数字、算式或省略单位均合法，不能据此扣分、要求补单位或推断错因。
- 仅 incorrect / partial 可把 diagnosis 替换为 {"category":"unknown","evidence":"从 submitted 逐字摘录的非空片段","question":"一个澄清问题"}。两个文本字段各不超过 160 字。无可引用内容则保留 null。
- category 限 concept（概念）、formula（公式）、calculation（计算）、unit（明确写错的单位或换算）、reading（读题）、unknown（证据不足）。仅提出候选，不确认原因。只看到最终数值时用 unknown，即使与某个常见错误吻合也不臆测思路。
- question 结合本题和学生实际填写的值，询问最能区分可能原因的一步，例如询问得到该值的算式或某个量的取值。不要诱导、泄露答案或要求重新作答。feedback 中不重复追问。
- 例如某题功率为 36 W，通电 4 分钟，要求电能。学生写 144 J 时可问“算 144 时，你给时间代入了什么数，单位是什么？”；写 36 J 时可问“你算出的 36 表示哪个物理量？”。仅在题目和作答支持时使用，两个数值本身都不能确定错因。
