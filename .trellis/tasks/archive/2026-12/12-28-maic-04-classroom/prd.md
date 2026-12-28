# 原生课堂入口与播放

## Goal

在 02 桥接和 03 场景定义完成后，验证 OpenMAIC 原生课堂作为课内呈现/交互执行面，同时保持 LangGraph 对教学决策的独占权。

## Requirements

- 覆盖原生入口与播放、互动实验、课内聊天追问、语音位置、白板、回放、同阶段普通页自由切换和必答锁。
- OpenMAIC 执行所有课堂交互；LangGraph 独占教学路径、必答、正式判题、补救、进度与学习证据。
- 不重写 OpenMAIC 界面，不用旧阅读定时驱动课堂；课堂断点与教学进度分离。
- 依赖 `maic-02-bridge` 与 `maic-03-scenes`，保持原版入口可回退。
- 原版 playback 的 discussion 确认/跳过与 `cue_user` 交棒由 OpenMAIC 执行；讲解中的任意追问/可选启发若由 OpenMAIC 回答，只记旁路事件，不投 `/turn question`、不触发 `followup_agent`、不改进度。
- 题前求助只走后端既有 `hint` 或 `question→student_turn→followup_agent` 受控内容，由 OpenMAIC 呈现；禁止双答、泄题或官方聊天直连绕过 gate。
- 必答理解检查必须携带 `gate_id` 并获得后端许可；不可用可跳 discussion 充当锁。正式 `submit` 遵守 `practice/review` 等后端动作限制，结束回同题/原断点，过期事件不得自动前进。

## Acceptance Criteria

- [x] 每项课堂能力有原版行为、桥接命令/事件、失败回退和证据。
- [x] 同阶段普通页可自由切换，必答锁仍由 LangGraph 判定且不可绕过。
- [x] 追问、语音、白板、回放不会丢失或伪造教学进度；不依赖旧阅读定时器。
- [x] 课堂旁路追问不进入 `/turn question`；题前求助和必答理解检查分别走既有后端路径，并验证 `gate_id`/许可、正式 submit 与断点恢复。
- [x] 真实断线/刷新/恢复后状态隔离且不重复写学习证据。
