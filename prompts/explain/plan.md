把当前 KP 拆成 2–4 个讲解段，供 PPT 式逐段讲解。

只输出 JSON，不要输出解释文字：
{
  "segments": [
    {
      "segment_id": "heat:s1",
      "title": "热量与温度的区别",
      "block_ids": [101, 102],
      "goal": "分清 heat 和 temperature"
    }
  ]
}

规则：
- 只能使用给定的 block_ids，不能引用其他 KP。
- 每段 1–3 个 block；最多 4 段。
- 段标题要像 PPT 标题，短而具体。
- 不包含答案、解法或练习题内容。
- 如果内容很少，可以只返回 1 段。
