# 设计：原生课堂入口与播放

## 责任分配

- OpenMAIC 执行入口、场景动作、互动实验、聊天呈现、语音播放位置、白板和回放。
- LangGraph 通过 02 契约下发教学允许范围与必答门槛，并独占教学路径、正式判题、补救和进度。

## 课堂状态

播放器断点、互动状态、追问上下文、白板内容和浏览位置与 lesson/KP 掌握证据分离。普通页允许同阶段自由切换；必答节点由权威教学状态锁定，课堂不能本地绕过。

## 对话分流与必答

原版 playback discussion 的确认/跳过以及 `cue_user` 对话交棒由 OpenMAIC 执行。讲解中的任意追问或可选启发若在 OpenMAIC 侧回答，只经桥记录旁路事件，不发送 `/turn question`、不触发 `followup_agent`、不改变进度。题前求助则只走 LangGraph 原有 `hint` 或 `question→student_turn→followup_agent`，OpenMAIC 只呈现受控返回，防止双答、泄题和官方聊天绕过。

理解检查是后端 gate：命令必须带 `gate_id` 且有后端许可；可确认/跳过的 discussion 不是必答锁。正式 `submit` 服从 `practice/review` 等 prompt/actions 限制；结束回到同题或原讲解断点，过期事件不自动前进。

## 兼容与回退

不重写 OpenMAIC 界面，不以旧阅读定时器推动课堂。桥接或互动失败时保留原生课堂入口、记录错误并回退到最近确认断点；不得把 UI 成功渲染写成教学成功。
