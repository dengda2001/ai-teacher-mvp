把当前 KP 拆成 1–4 个讲解段，供 PPT 式逐段讲解。

只输出 JSON，不要输出解释文字：
{
  "segments": [
    {
      "segment_id": "<kp_id>:s1",
      "title": "核心概念与定义",
      "block_ids": [101, 102],
      "goal": "说清这一段的定义和适用条件"
    }
  ]
}

规则：
- 只能使用给定的 block_ids，不能引用其他 KP。
- 所有给定的 block_ids 都必须被恰好覆盖一次，不能漏、不能重复。
- 结合 strategy 规划：worked_example 可把例题相关 block 放在前面，step_by_step 按步骤/过程分组。
- 默认每段 1–3 个 block；总共 1–4 段。如果 block 超过 12 个，可适当放宽每段数量，但仍必须全覆盖且不超过 4 段。
- segment_id 用 `<kp_id>:s<序号>`，不要照抄示例里的固定数字。
- 段标题要像 PPT 标题，短而具体；goal 用一句话说明这一段要学生掌握什么。
- 不包含答案、解法、练习题内容或学生个人信息。
