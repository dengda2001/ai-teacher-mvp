# MAIC-15C-6B 通用 AI 自动生成链路集成

## Goal

为任意合法的 New Book 知识点建立一条可追溯、可审核、可隔离运行的 AI 讲解生成链路：教材原文与原图只作为带指纹的来源，模型生成真正的教师讲稿（不得把原文直接当朗读稿），再生成 15C-3 视觉计划，交给 15C-4/15C-5/15C-6 同步渲染，审核后的不可变版本才可进入 OpenMAIC 隔离课堂。

## Background and confirmed facts

- New Book HTML 是权威教材来源；现有 `app/openmaic_new_book.py`、`app/openmaic_visual_source.py` 已提供快照/审核/原图指纹边界。
- 15C-3 输出 `openmaic-visual-plan/1` 候选，15C-4 只执行 SVG 白名单动作，15C-5 负责原图证据，15C-6 负责 `speech_index`、字幕、时钟、暂停/恢复/降级同步。
- 现有 `app/openmaic_teacher_script.py`、`app/openmaic_visual_plan.py` 与对应 CLI 已有版本化缓存和审核状态，可作为通用契约的上下游，而不是按课程名增加分支。
- 15C-7 仍是开发完成后的冷生成、缓存对照、教师人工审核和跨学科盲测；本任务不能提前抽盲测或宣称全量上线。

## Requirements

1. **合法 KP 输入**：接收 New Book 章节/页面/锚点、KP 标识、原图选择器、语言和生成配置；非法或缺失来源必须阻断，不得通过课程名特判。
2. **来源证据**：为原文、原图、解析器/提示词/模型与目标版本计算稳定指纹；候选全程可回溯，原图缺失、损坏或指纹变化时保留原版并报告降级。
3. **真实讲稿**：AI 输出面向学生的解释、提问、停顿和误区引导，必须与原文区分并保留来源引用；禁止把教材原文直接复制为朗读文本，禁止伪造模型或审核结果。
4. **视觉链路**：讲稿作为 15C-3 输入，输出合法视觉计划，再交给 15C-4/5/6；每个动作与 `speech_index`、字幕和时钟一致，双字幕/深色主题联动有明确契约和失败回退。
5. **审核缓存**：缓存键包含来源、讲稿、视觉计划、模板/引擎版本和语言；命中必须校验 checksum。只有显式教师审核的不可变 revision 才能进入发布候选，未通过时保留原版。
6. **隔离课堂**：审核版本可导出到 OpenMAIC 隔离课堂并记录版本/来源/同步日志；课堂仍由现有 LangGraph 负责正式回答、判题、掌握度和进度事件。
7. **兼容边界**：不改变原路径题目、原生单选/实验、旧预览或 LangGraph；不引入 LangGraph 替代实现；不提前进行 15C-7 随机三科盲测。

## Acceptance Criteria

- [ ] 任意一个合法 KP（不依赖物理/数学课程名）可完成 `source -> script -> visual-plan -> render/sync -> review-cache -> isolated-classroom` 的离线链路，产物包含来源与版本指纹。
- [ ] 生成讲稿与教材原文有可验证的非复制边界，并保留原文/原图引用；输入或资产异常时返回可读失败报告且原版仍可用。
- [ ] 重复执行相同输入命中审核缓存；改变任一来源、讲稿、规划器、渲染器或语言版本会产生新 revision，不污染旧审核版本。
- [ ] 15C-4/5/6 消费的是同一视觉 revision；字幕、讲稿气泡和视觉动作按 `speech_index` 对齐，双字幕不重复朗读，深色主题状态能传入视觉呈现；暂停/恢复/断线失败停在当前锚点并回退静态原图/字幕。
- [ ] 未审核或审核拒绝的候选无法导入可发布课堂；隔离课堂日志不产生正式判题/进度事件，原生单选实验仍按既有路径工作。
- [ ] 物理 `heat` 与数学 `circles` 仅作为真实 API/链路回归样例，不作为实现分支；本任务不抽取新的 15C-7 盲测样本。

## Out of scope

- 不做教师最终教学判断、跨学科随机盲测、三科抽样或全量上线声明（留给 15C-7）。
- 不替换 New Book 原文、原图、原题、答案、解析或原生互动，不重写 LangGraph 判题/进度。
- 不接入真实 TTS/ASR 密钥；只保留语音时钟兼容字段和字幕节奏回退。

## Dependencies

严格依赖链：15A 讲稿 → 15B 原生锚点/cue/Quiz → 15C 真实分支与恢复 → 15C-2 动态板书 → 15C-3 视觉计划 → 15C-4 SVG interactive → 15C-5 原图指纹 → 15C-6 同步控制 → **15C-6B 本通用生成编排** → 15C-7 冷生成/人工盲测。15D 主线继续等待 15C-7；15D-0 独立例外不改变该顺序。

## Goal

Integrate generic legal-KP AI script, visual planning/render synchronization, review cache, and isolated classroom flow.

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
