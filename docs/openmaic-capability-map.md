# OpenMAIC 能力全景与课堂体验差距评估

> 核对日期：2026-12-30。上游快照：`de331b9dcccf62d51475637292b091ef61f2c6c3`（`/private/tmp/omaic27/OpenMAIC-main`）；本项目状态核对到 `ce55f01`。上游能力总览另见 [openmaic-capabilities.md](openmaic-capabilities.md)，集成边界见 [openmaic-integration.md](openmaic-integration.md)。

## 0. 一句话定位

OpenMAIC 不是单一 Agent，也没有使用 LangGraph。它是 TypeScript/Next.js 全栈应用的组合：**确定性课堂播放引擎 + LLM 内容生成管线 + 自研 Director/Child 多智能体答疑循环 + 原生 Quiz/互动/PBL 场景 + 多端课堂界面**。本项目保留 Python LangGraph 作为正式教学控制面与证据系统，OpenMAIC 负责课堂呈现与交互。

## 1. 动态讲解与视觉呈现

### 1.1 幻灯片（slide）

- 画布元素（`packages/@openmaic/dsl/src/slides.ts`）：`text`（HTML）、`image`、`shape`、`line`（含箭头/虚线）、`chart`（bar/column/line/pie/ring/area/radar/scatter）、`table`、`latex`（KaTeX）、`video`、`audio`、`code`。
- 元素支持位置、尺寸、旋转、透明度、填充、线宽、主题色、背景、视口比例等排版属性。
- **限制**：DSL 虽有 `animations?: PPTAnimation[]` 字段，但渲染器没有消费它——原生 slide 元素没有逐个入场/出现动画，进入场景时元素全部可见；翻页与场景切换有过渡动画。

### 1.2 21 种播放动作（`packages/@openmaic/dsl/src/action.ts`）

| 类别 | 动作 | 说明 |
| --- | --- | --- |
| 讲解 | `speech` | 教师旁白；等待 TTS 播放完成，文字同步作为字幕 |
| 视觉聚焦 | `spotlight`、`laser` | 聚光灯压暗其他元素；激光点是飞入动画（光环+核心+呼吸）并指向目标元素中心；约 5 秒自动清除 |
| 视频 | `play_video` | 播放 slide 上的视频元素，等播完再下一步 |
| 白板 | `wb_open`、`wb_draw_text`、`wb_draw_shape`、`wb_draw_chart`、`wb_draw_latex`、`wb_draw_table`、`wb_draw_line`、`wb_draw_code`、`wb_edit_code`、`wb_clear`、`wb_delete`、`wb_close` | 白板浮层；见 1.3 |
| 互动组件 | `widget_highlight`、`widget_setState`、`widget_annotation`、`widget_reveal` | 向交互 iframe postMessage |
| 讨论 | `discussion` | 发起多智能体圆桌讨论，通常放在 slide 动作序列末尾 |

### 1.3 白板与“逐行写出公式”的真实能力（`lib/action/engine.ts`、`components/whiteboard/whiteboard-canvas.tsx`）

- 白板坐标约 1000×562.5；动作依次执行并等待动画（`WB_OPEN_MS`/`WB_DRAW_MS`）。
- 文本、形状、图表、LaTeX 公式、表格、线/箭头每次加入时以 **0.45s 淡入 + 缩放 + 模糊消散 + 上浮**动画出现（`AnimatedElementBase`）；`wb_clear` 是逐个旋转缩小模糊消失的级联动画。
- 代码块支持逐行/打字机式输出（`packages/@openmaic/renderer/src/elements/code/BaseCodeElement.tsx`）。
- **不是逐笔手写**：`wb_draw_latex` 是整块公式渲染后以块动画浮现，不能原生做到“笔尖从左到右逐符号跟写”。要实现逐笔效果，只能：
  1. 把公式拆成多个 `wb_draw_latex` 片段按顺序出现；
  2. 用自定义 `interactive` HTML 组件实现动画（`widget_reveal`/`widget_highlight` 驱动）；
  3. 接受块浮现动画（已比静态电子书强很多）。
- `laser`/`spotlight` 只面向 **slide canvas 元素**（通过 `elementId`），不能直接指向白板元素；白板内强调可用 `wb_draw_line`/`wb_draw_shape` 或先规划好 slide 元素。

### 1.4 互动场景（interactive）

- 6 种 widgetType：`simulation`、`diagram`、`code`、`game`、`visualization3d`、`procedural-skill`。
- 自包含 HTML；协议要求响应 `SET_WIDGET_STATE`、`HIGHLIGHT_ELEMENT`、`ANNOTATE_ELEMENT`、`REVEAL_ELEMENT`（`packages/@openmaic/generation/templates/*-content/system.md`）。
- HTML 内可做任意 CSS/JS 动画（Canvas/SVG/Three.js），是“逐项揭示、自定义图形、拖拽实验”自由度最高的方式。
- 官方生成模板：simulation/diagram/game/code/visualization3d/procedural-skill 内容与 interactive-actions 动作；支持 hosted interactive libraries 与离线内联。

### 1.5 原生 Quiz

- 题型：`single` 单选、`multiple` 多选、`short_answer` 简答（文本框，支持语音转文字）。
- 流程：封面 → 作答（保存草稿）→ 提交 → 评分/解析 → 重做；有未判分（ungraded）与重试。
- 判分（`lib/quiz/grading.ts`、`lib/server/quizzes/grade.ts`）：选择/多选浏览器本地按 `answer` key 判分；简答调 runtime LLM 按 `commentPrompt` 评分并返回 `aiComment`。
- 原版 Quiz 判分不写本项目的正式 verdict/掌握度；本项目正式提交必须走 LangGraph。

### 1.6 PBL 场景

- 角色选择、里程碑、四阶段（讨论决策 → 审阅计划 → 编写测试代码 → 回顾测验）。
- mentor/planner/coder 三类 AI 伙伴；代码工作区/终端/预览、离线 sandbox 检查后发布；移动端只保留简介。

## 2. 提问、答疑与多智能体交互

- **课堂答疑 Agent Loop**（`lib/chat/pi/director-loop.ts`，TypeScript + pi-agent-core/AI SDK，非 LangGraph）：
  - Director 读当前场景/白板/交互状态，可调用 Child（教师/同学 persona）回答；
  - 工具：`read_scene`、`call_agent`、`cue_user`、课堂动作（spotlight/laser/白板文字·形状·线·公式·表格·图表·代码/播放视频）、交互状态读取、web search/fetch；
  - 学生提问会暂停当前讲解，老师可引用当前课件/白板对象回答，结束回到断点。
- **cue_user**：教师停在明确锚点，给 2–4 个快捷选项 + “自由回答”输入；快捷选项只是表达提示，不是作答。
- **discussion / 圆桌**：多个人设 agent 讨论，学生可加入或被点名；配合白板讲解。
- **学生打断/插话**：随时输入或使用 `t` 输入，暂停→回答→恢复。
- **语音**：多 provider TTS（含 voice cloning / 自托管）、ASR（浏览器/FunASR）、语速/音量/静音；无 TTS 时按阅读时间推进字幕。
- **笔记与回顾**：课堂笔记面板、review outline 开关、会话历史、回放、进度恢复。
- **Agent 配置**：AgentConfig（id/name/persona/avatar/allowedActions/priority/voice），预设或自动生成；学生可选 agent 数量/音色。

## 3. 页面布局与课堂体验

- **桌面端**：主舞台（slide/quiz/interactive/PBL）+ 可折叠目录侧栏 + 可折叠聊天区（消息流、输入框、语音按钮）+ 底部播放条（播放/暂停、上一页/下一页、倍速、重播/重置、字幕等）+ 白板浮窗（可拖拽/缩放/历史/清空）。
- **移动端**：顶部舞台 + 下方 tab（课堂/目录/笔记/聊天）+ 移动播放栏；interactive iframe 采用整页缩放，文字会偏小。
- **主题与语言**：浅色/深色、12 locale；响应式；Quiz 专注布局；PBL 工作区。
- **设置**：TTS 音色/语速/音量、ASR 语言、自动播放（默认关）、播放速度、主题、模型 provider、agent 选择/数量/音色、review outline、布局尺寸。
- **自动播放规则**：默认 `autoPlayLecture=false`；即使开启，只有 slide 播完自动进入下一页，`interactive`/`quiz`/`pbl` 播完固定进入 hold 等学生（`PlaybackChromeRoot.tsx`、`lib/standalone-player/playback/controller.ts`）。

## 4. 内容生成、制作与导出

- 两阶段生成：主题/材料 → 大纲 → 场景（slide/quiz/interactive/PBL）；有每类内容与动作的 LLM 模板（slide-content/slide-actions、quiz-content/quiz-actions、各 widget content、interactive-actions、pbl-actions 等）。
- 材料：PDF/Word/PPTX/表格/文本/Markdown/图片/音频/视频；OCR（MinerU/MiniCPM-OCR）、ASR、视频关键帧、本地 PPTX 提取。
- Workbench Agent：对话式规划/编辑课程、场景增删改排序、旁白编辑、材料抽取/检索、媒体复用/生成、PPTX 导入、预览；lease/heartbeat/恢复/取消/事件回放；默认关闭，需 tool-calling 模型。
- 外部 Skill：`skills/openmaic/SKILL.md` 可被 OpenClaw/Codex 等加载，触发课程生成。
- 导出：PPTX、Resource Pack、Offline HTML（带/不带旁白，支持字幕/聚光灯/激光/Quiz/互动）、Classroom ZIP、CLI。
- Provider：多家云端 LLM/图片/视频/TTS + 本地 Ollama/Lemonade/FunASR/VoxCPM2；slot 配置、fallback、锁定。
- 数据与权限：PostgreSQL（可选 S3）、bundled database；访问码/owner/共享；课程/文件夹/聊天/learner sessions/媒体。

## 5. 上游明确边界

- 没有课程掌握度/学习证据/知识点门控/题库审核体系；答疑与判分是通用 LLM 行为。
- 白板不是逐笔手写动画；slide 无逐元素入场动画；auto-play 默认关且只对 slide 生效。
- 移动端 interactive 整页缩放可读性有限；PBL 等 heavy 功能依赖配置与 provider；Workbench 默认关闭。
- 离线导出受 CORS/外部资源影响；多智能体答疑质量/成本/延迟依赖模型与上下文。

## 6. 对照本项目的业务差距（目标：教材型“活老师”AI 助教）

业务目标：以 New Book 教材为依据带学生走完整本书——知识点讲解、例题、习题、可再出题；不是复读机或电子书，而是会停下来问、发散、引导思考、边写公式边讲的老师。

| 能力 | 本项目状态（ce55f01） | 业务判断 |
| --- | --- | --- |
| 教材解析/题库/审核/发布/分配/LangGraph 教学图与证据 | 已有并持续 | 核心护城河，保留 |
| 15A 自然讲稿 | 物理 heat 试点完成；数学/化学仍旧模板 | **P0**：铺到数学/化学/整本教材 |
| 15C-2 动态板书/公式逐行/激光/渐进动画 | 仅规划（`12-30-maic-15c-2-dynamic-board-animation`），基线 29 页 `wb_* = 0` | **P0**：解决“电子书感”的最大缺口；已做 heat 首版垂直切片 |
| 整页阅读 → 分段讲解页 | reading 仍是整页教材 HTML 一次性显示 | **P0**：改成分段讲解页 + 原图/原文常驻参考 |
| 15C 停顿/等待/真实分支/恢复 | in_progress（heat rehearsal + `openmaic_branch.py` + `OpenMaicTeaching.tsx`） | **P0**：收尾并推广到全 KP |
| 15D-0 概念自测 single | 仅隔离 rehearsal（3 题独立 preview） | **P1**：嵌入 heat practice 前的 1 道 single，即时反馈 |
| 15D-1 分步例题支架 | 未做 | **P1**：选公式→填数值→自主作答 |
| 15D-2 正式练习/多空/LangGraph 判题 | 未做（仅有 preview） | **P1**：正式证据闭环 |
| 课中自由答疑 Agent | 未接；课堂追问 `bypass_asked` 仅记录 | **P1**：高价值但需限制上下文/防泄题/不写正式证据 |
| TTS/ASR 语音 | 仅契约 | **P1/P2**：先 TTS + 字幕回退 |
| 数学/化学互动组件 | 数学扇形仍旧滑块，化学仅 rehearsal | **P1**：模板化升级 |
| 批量制作/审核/发布/局部重生成 | 任务 16/17 规划 | **P1**：整书覆盖的运营前提 |
| 移动端可读性 | 原生整页缩放字偏小 | **P2**：视学生端设备占比 |
| 多智能体同学/圆桌/讨论 | 未用 | **P2**：加分项，非核心；注意成本与干扰 |
| PBL/编程/3D/游戏/代码组件 | 未用 | **P3**：与教材辅导主线弱相关，后置 |
| 导出/图片视频生成/语音克隆/Workbench 编辑 | 未用 | **P3**：发行/运营增强 |

## 7. 落地顺序与验收建议

1. 收尾 15C（heat 分支/等待/恢复推广）。
2. 15C-2 动态板书 + 渐进呈现；把整页 reading 改成分段讲解页 + 原文参考；先物理 heat，再数学/化学。
3. 15A 讲稿铺开到数学/化学/整本教材（模板化 + 校验 + 人工审核）。
4. 15D-0 → 15D-1 → 15D-2。
5. 受控课中答疑 + 数学/化学互动组件升级 + TTS/ASR。
6. 批量制作/审核/发布/分配（16/17）；再评估多智能体讨论、移动端、导出等。

体验验收不看“功能有没有做”，看每节课的节拍：讲一句 → 屏幕出现一个变化 → 停一下问 → 学生回应 → 老师按回应继续；一次性整页铺开的内容越少越好；不同回答带来的讲法差异可回放；教师人工试听判定“不像念电子书”。

## 8. 通用底座设计（动态板书）

- 课堂呈现不按课程写代码：`content/openmaic_boards/<course>.<kp>.json` 是声明式 `openmaic-board/1` 板书脚本（讲稿、白板动作、slide 引用、思考题、来源锚点），`app/openmaic_board.py` 是通用校验器与编译器，`scripts/openmaic_board_preview.py` 可对任意 spec/知识点生成预览。
- 教师后台编辑的是这份脚本（改文字/公式/顺序/高亮），不是代码；LLM 可基于教材锚点与 15A 讲稿生成候选 spec，校验后再人工审核。
- 原生白板能力边界：`wb_draw_latex` 是整块淡入，`laser` 只作用于 slide 元素。要做“公式从左到右逐项浮现 + 激光/光标跟随”，采用**通用 interactive 组件 `guided-board`**（MAIC-15C-2B，schema `openmaic-guided-board/1`）：一次开发、所有课程复用，读取同一份 spec 的 `lines/parts/steps` 数据，不按课程定制；原生白板 + 讲述作为默认简版和降级路径。实现：`content/openmaic_boards/guided_board.template.html`、`app/openmaic_guided_board.py`、`content/openmaic_boards/*.guided.json`；首个样例为 `physics_heat.heat.guided.json`。
- 主题/动画 token（MAIC-15C-2C）：`openmaic-guided-board/1` 可选 `theme`（配色/字体/圆角）与 `animation`（`wipe|fade`、`revealMs/staggerMs/sweepMs/focusMs`、`pointer: laser|none`），全局默认 + spec 覆盖；模板版本/哈希与 spec 哈希写入 `plan.board`，改模板自动产生新版本。
- spec 候选生成与教师版本库（MAIC-15C-2D）：`prompts/openmaic/guided_board/system.md` + `app/openmaic_guided_spec.py` + `scripts/openmaic_guided_spec.py`：从任意 KP 的 15A 讲稿/source_quotes 生成可校验 `openmaic-guided-board/1` 候选（缓存/ledger/预算/反馈重试），教师可编辑 JSON 后 `submit/approve/latest`（append-only、防篡改、可回滚）。
