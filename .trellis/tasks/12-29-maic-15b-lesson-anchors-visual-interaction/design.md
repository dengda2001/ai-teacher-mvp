# MAIC-15B 技术设计

## 数据流

`sourceAnchor → native slide/action/widget → cue_user 或 Quiz → bridge event → LangGraph（仅正式提交）`。课堂播放状态、cue 草稿、Quiz 草稿和正式教学状态分开保存。

## 原生接口

`cue_user` 的 payload 含 `interactionId`、`anchorId`、`prompt`、2–4 个快捷选项和 `freeResponse` 配置；Quiz payload 含题型、版本、题面、`answers[]` 多空定义和 `attemptId`。桥接层校验身份、版本、顺序和幂等后再呈现或转发。

## 回退

原生控件不可用、事件契约不完整或答案隔离失败时回退到原版课堂/只读预览，不以普通聊天或播放器事件替代 Quiz 或正式提交。
