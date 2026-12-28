# Runtime 基线与原版启动

## Goal

固定 OpenMAIC `de331b9` 的独立原版 Next/Runtime 单教师本地启动与基线证据，确认原生 SDK 能力边界。

## Requirements

- 记录可复现安装、启动、健康检查、课堂打开、导出/恢复和停止命令。
- 录制原版课堂基线：入口、播放、互动、追问、白板、回放、错误和回退。
- 核对原生 SDK/API；`copyCourse` 当前返回 `NOT_IMPLEMENTED` 必须记录为事实，不得作为依赖或补写实现。
- 设计教师身份/课程实例隔离、配置注入和原版入口回退；不得记录密钥。

## Acceptance Criteria

- [ ] 快照、端口、命令和证据可由另一位执行者复现。
- [ ] SDK 能力表区分已验证、未验证和 `NOT_IMPLEMENTED`。
- [ ] 身份隔离、异常回退和停止条件有可执行检查。
