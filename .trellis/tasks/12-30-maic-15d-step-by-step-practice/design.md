# MAIC-15D 技术设计

## 两层题流

`worked_example` 是可回看、可提示的教学层；`formal_practice` 是版本化原题 Quiz 层。两层共享来源锚点但不共享答案状态。例题支架事件只进入课堂记录，正式提交才进入 LangGraph。

## Quiz 契约

```json
{
  "questionVersionId": "…",
  "type": "single|multiple|short_answer",
  "attemptId": "…",
  "answers": [{"blankId": "a", "order": 0, "inputType": "numeric|unit|expression|text", "value": "…", "unit": "…"}]
}
```

单选/多选的 `answers[]` 仍使用稳定选项 ID；短答和多空使用稳定 `blankId`。服务端拒绝重复、缺失、未知或跨版本字段，规范化后才交给 LangGraph。单位和表达式保留原始文本，同时提供后端可判定的规范值；不在 OpenMAIC 本地决定正式对错。

## 回退与兼容

原题无法绑定版本、LangGraph 不可用或答案隔离失败时只显示原题只读/重试状态，不把教学支架当正式练习，不覆盖旧题或旧答案。
