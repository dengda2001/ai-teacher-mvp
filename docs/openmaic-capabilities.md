# OpenMAIC 全产品能力清单（上游核对版）

> 核对日期：2026-12-27（Asia/Shanghai）。产品清单以 [OpenMAIC 本地源码快照](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3) 的 README 为依据；中途提问见第 9 节源码核对。项目在 ai-teacher-mvp 中保留教学路径，课堂侧只采用 OpenMAIC 原版课堂能力。集成专项见 [openmaic-integration.md](openmaic-integration.md)。

## 0. 版本、定位与证据边界

- **项目**：OpenMAIC（Open Multi-Agent Interactive Classroom），清华大学 THU-MAIC 团队的开源多智能体互动课堂平台。README 将其定位为把任意主题或文档转成互动课堂。
- **最新发布**：`v1.7.1`，2026-12-22，`v1.7.0` 的补丁版；没有配置、数据库或 API 变更，主要修复 provider transport 的解压响应大小限制。README 建议所有部署升级到该版本。
- **上一主要版本**：`v1.7.0`，2026-12-18；四阶段 PBL 课堂、可运行编程项目创作、本地 PPTX 提取、ElevenLabs voice cloning、按模型校验图片/视频选项。
- **本文的“原生”**：本地 README 明确列出且属于仓库产品能力；“需配置”表示能力存在但需要 provider、环境变量、运行时或外部服务；“未证实”表示 README 未给出足够的版本、配置或运行时证据，本文不把它当作默认可用承诺。

主要来源：

- [GitHub README（英文，核对快照）](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/README.md)（功能总览、输入输出、部署、集成、限制）
- [GitHub README（简体中文）](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/README-zh.md)
- [GitHub Release v1.7.1](https://github.com/THU-MAIC/OpenMAIC/releases/tag/v1.7.1)（当前发布说明）
- [官方在线入口](https://open.maic.chat/)（README 的 Live Demo 链接）
- [官方 Getting Started](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/docs/content/docs/getting-started.mdx)（安装、配置、输入格式边界）

## 1. 制作入口与输入输出

### 1.1 课程制作入口

- **主题生成**：输入自然语言主题/教学目标，点击 Generate，由 AI 教师生成完整多场景课堂。原生；最小配置需要一个 LLM provider。
- **材料驱动生成**：上传学习材料后走“Outline → Scenes”两阶段管线：先生成结构化课程大纲，再将大纲项生成 slides、quiz、interactive 或 PBL 场景。原生。
- **工作台对话制作**：启用 Workbench 后，可通过持续会话规划课程、追加要求和编辑单个场景；会话可在 worker 重启后恢复。需显式开启 `NEXT_PUBLIC_WORKBENCH_ENABLED` 与 `OPENMAIC_AGENT_RUNTIME_ENABLED`。
- **网页/IDE/聊天入口**：仓库提供 `skills/openmaic/SKILL.md`，可由 OpenClaw、Codex、DeepSeek、WorkBuddy 等 agent workbench 加载；OpenClaw 还可从飞书、Slack、Discord、Telegram、WhatsApp 等消息入口触发。属于官方 skill/集成能力，不等于课堂服务本身内置这些 IM 连接器。

### 1.2 支持的输入材料

README 明列的材料类型包括：PDF、Word、PowerPoint、spreadsheet、文本/Markdown、图片、音频、视频；实际可用格式取决于所选解析器。原生材料管线支持文档、音频、视频提取，视频可产生带时间戳转写与 keyframes；需配置 ASR，且本地音视频提取需要系统 `ffmpeg`/`ffprobe`。

- PPTX：工作台可导入并尽量保留版式；v1.7.0 增加本地 PPTX 提取。
- PDF/复杂文档：可使用内置/可选解析器；MinerU、MiniCPM-OCR 等是可接入的解析 provider，不应视为每个部署的默认依赖。
- 任意文件上传：Workbench 支持附件条、缩略图、粘贴/拖放；能否正确抽取由 parser 能力决定。

### 1.3 生成结果与导出

- **课堂**：多场景课程，包含 slide、quiz、interactive、PBL 等；原生。
- **PowerPoint `.pptx`**：可编辑 slides，支持图片、图表和 LaTeX 公式。interactive/quiz/PBL 可保留为带“Open online”按钮和二维码的占位页；不是把所有互动逻辑等价转换成 PPT 原生交互。
- **Resource Pack**：PPTX + 每个 interactive 场景的自包含网页。
- **Offline HTML**：单文件离线播放课堂，支持旁白字幕、聚光灯/激光、slide video、quiz、interactive；可带或不带旁白。
- **Classroom ZIP / `.maic.zip`**：课程结构与媒体，用于备份、分享和跨部署迁移；服务器后台生成/导入，也有 `openmaic export <course-id>` CLI。
- 离线导出会尝试内联 KaTeX、Three.js、Tailwind CDN、Google Fonts 和图片；CORS 受限资源若导出时抓不到会保留 URL，因此“完全离线”不是所有外部资源的无条件保证。

## 2. 工作台（Agent Workbench）

- **空间结构**：搜索、My courses、knowledge base、会话/课程列表、文件夹、账号菜单（语言、主题、模型设置、项目链接），聊天窗与课堂窗并列；课程可开 tab，课堂支持 `Learn | Edit`。
- **课程组织**：规划多课次 curriculum；新建课程/文件夹；重命名、移动课程。
- **课程/场景编辑**：读取和搜索 stage DSL；原子修改单场景；生成、复制、插入、删除、重排页面；编辑旁白和 deck 结构。
- **材料工作流**：上传文件；抽取文档、音频、视频；搜索抽取文本；抓取可信网页 URL；复用材料媒体。
- **媒体与课堂配置**：调用已配置 provider 生成图片/视频/旁白；导入 PPTX；渲染场景预览（在可用时）；列出声音、配置 agent roster、注册/克隆声音（须有可插拔注册适配器）。
- **可靠性**：数据库会话、lease、heartbeat、崩溃恢复、取消、follow-up steering、可回放事件流；每场景 revision counter 用于增量刷新。
- **权限/所有权**：工作台的写操作限制在 owner；stage ID 可作为读取非删除课程的 capability。具体 owner/auth 模式需部署配置，不能推断为完整多租户身份系统。
- **限制**：工作台默认关闭；需 build-time flag + server runtime + 可进行 tool calling 的 `agent` 模型。README 没有承诺所有 provider 都支持 agent tool calling。

## 3. 原版课堂体验

- **多智能体讲授**：AI teacher/AI classmates 实时讲解、讨论、互动；可有不同 persona/agent roster。原生课堂场景。
- **讲义播放**：slide 讲授、语音旁白、聚光灯效果、激光指针动画；白板上绘图、公式、流程图。
- **课堂讨论**：agent 主动发起讨论，学习者可随时加入或被点名。
- **圆桌辩论**：多个不同 persona 的 agent 围绕主题讨论并使用白板。
- **课堂 Q&A**：README 明列可自由提问，教师可用 slides、图表或白板回应；普通课堂提问流程见第 9 节。
- **播放控制**：v1.7.0 的 PBL/agent 回复支持暂停、继续、用新问题中断；PBL 运行项目预览在课程推进时不再重新加载。
- **响应式**：生成 interactive UI 宣称支持桌面、平板、iPad、移动端；界面支持 12 个 locale（11 种语言）与暗色模式。

## 4. 互动、测验与 PBL

### 4.1 Deep Interactive Mode

README 将 Deep Interactive Mode 定义为 hands-on、可探索学习，而非被动听课，列出五种 UI：

1. 3D visualization；
2. simulation/实验环境；
3. game/知识小游戏；
4. mind map；
5. online programming（浏览器内编写、测试、即时执行）。

AI teacher 可操作 UI：高亮区域、设置条件、给提示、引导注意力。具体每种 UI 的生成质量、浏览器执行隔离和可用模型没有在 README 中作统一保证。

### 4.2 Quiz / assessment

- 原生 quiz 场景支持单选、多选、简答；实时 AI grading 与反馈。
- 课程导出可保留 quiz；PPTX 中可保留为带 “Open online” 按钮和二维码的占位页，而不是完整的本地测验运行时。

### 4.3 PBL

- PBL 是原生场景类型：学习者选择角色，与 AI agents 围绕里程碑和交付物协作。
- v1.7.0 起每个 project milestone 为四阶段：讨论并决策 → 审阅计划 → 编写并测试代码 → 回顾与测验；三类 AI 伙伴为 mentor、planner、coder。
- 支持白板解释、代码高亮、avatar-sized assistant；工作台可生成 runnable programming project，在离线 sandbox 检查通过后发布。
- “可运行/离线 sandbox”是 PBL/Workbench 的产品能力描述；README 没有在本文所用材料中给出语言覆盖、资源配额或安全隔离的完整承诺。

## 5. 音频、视频、图片与搜索

- **图片生成**：通过配置的 server provider 生成课程插图；按模型进行图片选项校验。需 image slot/provider。
- **视频生成**：通过配置的 server provider 生成视频片段；v1.6.1 起对 Seedance/Kling 选项做按模型校验。需 video slot/provider；v1.7.1 对 provider 响应大小有硬限制。
- **TTS**：多 provider、可自定义 voice；课程旁白和 agent 讲解均依赖 tts 配置。
- **ASR/语音输入**：浏览器麦克风与 speech recognition，允许与 AI teacher 对话；FunASR、Lemonade 等可本地部署。需 asr provider/权限。
- **VoxCPM2**：官方 adapter 支持自托管 TTS、自然语言 voice prompt、上传/录音克隆声音；voice registration 只在 vLLM-Omni backend 可用，其他 backend 每次请求带 voice prompt。
- **本地媒体抽取**：ffmpeg/ffprobe 可抽取时间戳转写与视频 keyframes；ffmpeg 不是 npm 依赖，也不是启动必需项。
- **网页能力**：agents 可 web search、web fetch/抓取可信 URL，用于生成与课堂中的最新信息；是否可用取决于配置的 search/fetch provider 和网络环境。
- **多模态建议**：README 推荐开启插图、旁白、视频、web search、web fetch，但这只是推荐配置，不是零配置默认全部可用。

## 6. Provider、模型与配置能力

- Provider/slot 配置集中在 `openmaic.yml`，密钥留在 `.env.local`，slot 可为 outline、slide content、LLM、TTS、image、video、web search 等选择模型；可设置 `lock`、`allowUserKeys`、fallback 和 capability force-off。
- README 列出的 provider preset：OpenAI、Azure OpenAI、Anthropic、Amazon Bedrock、Google Gemini、DeepSeek、Qwen、Kimi、MiniMax、Grok/xAI、OpenRouter、TokenDance、Doubao、Tencent Hunyuan/TokenHub、Xiaomi MiMo、GLM/Zhipu、Ollama、Lemonade、FunASR，以及任意 OpenAI-compatible API。
- 本地 provider：Lemonade 可覆盖 LLM、图片、TTS、ASR；FunASR 可本地转写；VoxCPM2 可自托管 TTS。硬件、模型下载、性能和许可证由各 provider 决定。
- 用户可以在应用 Model Settings 接入/选择服务，但服务器可锁定 slot 或禁止 user keys；浏览器不会拿到服务器凭据。
- 模型授权有明确边界：有服务器 key 的 provider 只向用户暴露其 `models` 列表，以及 slot/default/fallback 需要的模型；未配置的模型不会被自动猜测。

## 7. 集成、部署与数据

- **本地开发（上游 README）**：Node.js 24+、pnpm 10+；`pnpm install` 后 `pnpm dev`。macOS、Linux glibc、Windows x64 可由首次启动创建 bundled database；Alpine/Windows ARM 需自有数据库或 Docker。本项目双课临时 checkout 的实际重启命令见[运行记录](../.trellis/tasks/12-27-openmaic-dual-pilot/research/run.md)，使用 `node --env-file=... launcher/next.mjs dev --port 3087`，不要套用 `pnpm dev`。
- **生产**：`pnpm build && pnpm start` 或 Docker；自有数据库支持 PostgreSQL 16。v1.2.0 起课程生成是长运行 server process，Vercel/其他 serverless 不支持；Vercel 仅到 1.1.x 分支有说明。
- **持久化**：课程文档、文件夹、聊天历史、learner sessions、媒体在 PostgreSQL（媒体可选 S3）；浏览器只保留设备级设置、播放位置和缓存。bundled database 与 checkout/data 目录需一起备份恢复。
- **跨部署迁移**：导出课堂 ZIP，再在另一部署导入；切换 `DATABASE_URL` 不会自动搬运课程。
- **访问控制**：`ACCESS_CODE` 可保护站点和 API，7 天签名 HTTP-only cookie；默认未设置时所有路由可达。更完整 owner/auth/JWT gateway 需按 Hosting and identity 文档配置。
- **SDK/二开**：仓库提供 `@openmaic/*` workspace packages，包含 DSL/validator、renderer、storage 等；官方 skill 提供二次开发引导。本文不把 SDK API 细节当成稳定公共 API，需按对应包版本核对。
- **导出/离线/内网**：Offline HTML、Resource Pack、Classroom ZIP 支持离线/内网场景；导出时能否抓取全部外部资源仍受 CORS/外部 URL 影响。
- **许可证**  本次核对的[仓库根目录 LICENSE](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/LICENSE) 为 MIT。集成时逐项核对实际版本、外部素材及依赖许可。

## 8. 明确限制、风险与未证实边界

- **模型/服务依赖**：除本地 provider 外，LLM、图片、视频、TTS、ASR、搜索和文档解析通常需要外部服务、API key、额度和网络；“一键生成”不等于无配置。
- **响应大小限制（v1.7.1）**：共享 provider transport 会限制 provider 响应解压后的大小；本地 README 未列出各类响应的具体阈值，部署容量规划应以对应 release 说明和实际压测为准。
- **导出大小限制**：Classroom ZIP 最大约 1 GB；其中每个音频、图片或视频文件最大 200 MB；超过 400 MB 的课堂有专门保存方式。PPTX/HTML 的精确媒体兼容性应以实际导出验证。
- **部署限制**：现代版本需要长运行 Node + PostgreSQL 语义；serverless 不是支持目标。Alpine/Windows ARM 不能依赖 bundled database。
- **工作台开关**：Workbench 默认关闭，且需要 agent runtime、数据库和支持 tool calling 的模型；因此不能把 README 中所有 workbench 能力视为经典课堂首页默认存在。
- **输入格式限制**：支持格式受 parser 选择影响；README 只给出典型范围，没有给出所有版本统一的大小、页数、编码和 OCR 上限。
- **外部媒体/离线限制**：CORS 受限或导出时不可达的资源可能仍保留 URL；旧导出文件不会自动获得新的离线内联能力，需要重新导出。
- **Provider 差异**：同一 slot 的能力、模型选项、速度、上下文、voice cloning、video 参数和错误行为由 provider/model 决定；官方 release 已多次增加按模型校验，不能假设所有 provider 对等。
- **身份/多租户**：支持 single-user、shared owner、anonymous cookie 和可注册 auth method，但生产环境的身份、权限、配额、S3 出口和审计需要部署方配置；README 不承诺开箱即用的完整 SaaS 多租户。
- **未证实事项**：本文未核实具体模型清单、每种文档解析器的全部扩展名、PBL sandbox 的语言/资源配额、并发/性能 SLA、无障碍等级、自动课程质量或学习效果；这些不应作为 ai-teacher-mvp 的硬依赖。

## 9. 普通课堂中途提问与恢复播放

源码快照为 [main@de331b9](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3)。以下是静态源码核对，未在部署实例实测。发布记录与 main 快照分别记录，避免将开关或开发分支行为推断到线上。

1. [课堂入口](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/components/edit/PlaybackChromeRoot.tsx) 的 onInputActivate 暂停讲解和嵌入媒体。正在答疑时还会暂停语音和展示队列，后台可以继续接收事件。只打开输入框又取消时可手动继续。
2. [播放引擎](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/playback/engine.ts) 的 handleUserInterrupt 在发送时保存场景和动作序号，停止原讲解，进入 live。追问不会覆盖最初断点。恢复时通常从被打断的句首重讲，精度是动作级。
3. [会话请求](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/components/chat/use-chat-sessions.ts) 开启课堂白板工具。[问答路由](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/app/api/chat/pi/route.ts) 校验场景、所选元素和交互状态，调用导演循环。可引用课件或白板对象提问。回复可以包含文字、语音呈现和演示动作，取决于配置与模型。
4. [恢复条件](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/playback/auto-resume.ts) 要求问答打断过讲解，结束原因是 user_done 或 back_to_lesson，收尾经确认或超时，播放器空闲且仍有内容。单轮回答结束、报错或强制停止均不直接触发自动续播。

| 场景 | 源码确认的能力 | 限制 |
|---|---|---|
| 默认实时问答 | [动作清单](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/chat/pi/tools/classroom-actions.ts) 支持聚光灯、激光笔、已有视频及白板文字、形状、线、公式、表格、图表和代码 | [按场景和角色过滤](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/chat/pi/tool-schemas.ts)。聚光灯和激光笔面向幻灯片元素，整张位图内部的点线不会自动成为独立目标 |
| 可选 Native Child | [工具注册](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/chat/pi/tools/call-agent.ts) 支持有条件的聚光灯与白板 | [环境开关](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/config/feature-flags.ts) 默认关闭该分支。开启后还要检查聚光灯授权目标和白板服务，不能假设与默认分支完全相同 |
| 已生成交互课件 | [动画脚本](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation/templates/interactive-actions/system.md) 支持高亮、状态变更、标注、揭示。[问答可读取当前交互状态](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/chat/pi/interactive-state-evidence.ts) | 两条实时问答工具路径均未见任意修改交互组件状态或生成并插入新 HTML 实验的通用工具。白板分步绘制与生成可拖动实验是两种能力 |

## 10. 本项目已定边界与复用入口

- 课内以原版交互为验收基准，优先复用 [Stage](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/components/stage.tsx)、播放界面、对话和白板。首期一位教师，后期按需引入同学。课堂外风格统一延后。
- 现有 LangGraph 管教学路径、题库、评分与补救。已学可回看，当前阶段普通页可切换，必答节点不得绕过。浏览位置、讲解断点、教学进度分开保存。
- 共享标准教案，按学生状态选择分段；同一阶段普通页可自由切换，默认不超纲并关闭网搜、外部图片和视频。优先依据教材原图重绘，重要点线拆为可引用对象，讲解动作由 AI 编排。自动检查通过即可用，复杂图只标记建议复核，不额外设置一律人工前置；教师可预览、修改和重新生成。
- [生成](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation)、[动作定义](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/dsl)、[渲染](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer) 和 [导入](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/importer) 分属不同包。只导入文件无法自动连接本项目的教学门槛与问答状态。独立移植兼容性尚待验证。
- 建议首个验证用例选旋转图。讲到一半引用线段追问，观察高亮与白板，连续追问后回到原句，再确认回看不跳过必答题。实时创建全新交互实验暂未定范围。
