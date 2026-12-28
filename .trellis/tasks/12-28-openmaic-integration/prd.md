# OpenMAIC 原生课堂接入 AI 私教

## Goal

规划 OpenMAIC 原生课堂接入现有 AI 私教，保持原版课堂与 LangGraph 教学决策边界。

## Requirements

1. 规划以 OpenMAIC 原生课堂为课内呈现与交互执行面；现有 Python LangGraph 保留教学路径、知识点门槛、正式判题、补救、进度与学习证据。
2. 固定上游源码快照 `de331b9`，先建立可复现的独立原版 Next/Runtime 单教师本地基线；不得把未验证的 SDK/API 当作接入依赖。
3. 以 `maic-01-runtime` → `maic-02-bridge` → `maic-03-scenes` → `maic-04-classroom` 为主链；语音、判题、补救、制作和灰度按子任务依赖推进。
4. 课堂交互（播放、互动实验、追问、语音、白板、回放、同阶段普通页切换）由 OpenMAIC 执行；教学决策由 LangGraph 独占，浏览位置、讲解断点和教学进度分离保存。
5. 规划必须明确鉴权、身份隔离、版本绑定、幂等、乱序事件失效、故障恢复、回退和可观测性；本轮只做规划，不实施代码或切换旧双课任务；后续完成标准必须覆盖双课融合验收，而不是以规划文件本身作为产品通过。

桥接细则见 [02 教学桥接设计](../12-28-maic-02-bridge/design.md)；课堂细则见 [04 原生课堂设计](../12-28-maic-04-classroom/design.md)。

## Acceptance Criteria

- [ ] 形成 3 批里程碑与依赖图：运行基线（01）、桥接与场景（02/03）、课堂及能力扩展（04–09）。
- [ ] 每个子任务有明确输入、输出、前置依赖、可执行验收命令/证据和停止条件；未验证能力标为未验证。
- [ ] 01 明确 `copyCourse` 当前 `NOT_IMPLEMENTED` 只作事实记录，不进入依赖；原版启动失败时能回退并隔离身份。
- [ ] 02 明确 Python `/api/lessons`、`/turn` SSE、`/state` 为权威，并完成 lesson→KP/segment→version→scene/action 绑定与双向事件契约草案。
- [ ] 04 明确 OpenMAIC 执行课堂交互、LangGraph 独占教学决策，不重写 OpenMAIC 界面，不用旧阅读定时驱动。
- [ ] 后续实现完成后，09 必须用数学/物理双课完成原版入口、桥接、互动、正式判题、补救、恢复和灰度验收；仅有规划文档不算父任务完成。
- [ ] 在任何实现或联调前，若原版基线、鉴权/版本绑定、幂等恢复或必答锁无法验证，则停在规划/回退，不扩大范围。

## Notes

- 本父任务为 planning，当前不 start、不实现、不提交。
- 旧 `.trellis/tasks/12-27-openmaic-dual-pilot/`、两份 Demo 和原版导出保持原状态。
