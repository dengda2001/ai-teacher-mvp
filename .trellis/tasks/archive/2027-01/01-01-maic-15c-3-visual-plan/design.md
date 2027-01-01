# MAIC-15C-3 技术设计

输入为跨科讲稿/来源引用，输出声明式 `openmaic-visual-plan/1` 候选；规划器只产生呈现候选，OpenMAIC 执行，LangGraph 仍独占教学路径、正式判题和进度。

## Contract

`{schema, kp_id, source_refs:[selector], mode, reason, objects:[{id,type,role,...}], steps:[{speech_index,phase,actions:[{type,target}]}]}`。`mode`、对象类型、动作类型和 `phase` 采用白名单；画布固定 1000×600，讲稿序号必须存在且单调。

候选生成、校验、缓存、审核分层。缓存键包含来源指纹、讲稿版本、规划器版本和 schema；预算超限或校验失败返回原文/原图 fallback 与可审计错误，不自动修正成“成功”。
