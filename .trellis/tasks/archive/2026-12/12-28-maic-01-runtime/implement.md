# 执行计划：Runtime 基线

## 实现落点

- 上游运行落点：`/tmp/omaic27/OpenMAIC-main` 的固定 `de331b9` Next/Runtime、`launcher/next.mjs` 和本地无密钥配置；仓库只保存重建配置、证据和运行说明。
- 证据落点：`.trellis/tasks/12-28-maic-01-runtime/research/`，记录启动、健康检查、原版录制、SDK 调用响应、失败回退和停止条件。
- 如需本项目适配，仅允许在后续实现任务中落到 API/配置隔离层；不把 `copyCourse` 未实现伪装成可用接口。

- [x] 检查固定快照、依赖和端口，冷启动独立 Next/Runtime；固定启动脚本/配置并记录版本。
- [x] 执行健康检查、单教师登录/身份隔离、原版课堂打开、播放/互动/追问/白板/回放和导出恢复记录。
- [x] 调用并测试上游原生 SDK/API 能力；单独记录 `copyCourse` 的 `NOT_IMPLEMENTED`，不将其作为后续依赖。
- [x] 记录失败、回退、停止命令与证据路径。

## 可移植任务目录

归档或复制任务后不要写死目录名；从仓库根动态定位任务目录，再引用 `research/runtime.sh`、`research/sdk.mjs` 和 `research/evidence/`：

```bash
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
test -n "$TASK"
```

停止条件：快照不一致、身份串用、密钥泄漏、服务无法稳定复现或关键能力只有推测无响应证据。
