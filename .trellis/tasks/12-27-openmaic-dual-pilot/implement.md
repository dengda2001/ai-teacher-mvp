# 执行计划：双课原版 C 试跑与融合验收

> 本文是执行计划。阶段 A 保留原版并记录基线；阶段 B 允许在独立 demo/适配层实现可回滚的讲稿定位修复，不修改原版对照和 LangGraph 后端。负责人将证据写入 `research/run.md`；本任务不提交。

## 0. 运行前

- [ ] 读取 `prd.md`、`design.md`、`implement.jsonl`、`check.jsonl` 及关联文档。
- [ ] 检查临时源码 `/tmp/omaic27/OpenMAIC-main`、安装日志 `/tmp/omaic27/install.log`、快照 `de331b9`；确认 app 端口使用 `3087`。
- [ ] 已有构建依赖时用 `node --env-file=/Users/dd/projects/ai-teacher-mvp/.env launcher/next.mjs dev --port 3087` 重启；只有冷安装才用 `npx --yes pnpm@10.28.0 install --frozen-lockfile`，且先确认没有同端口进程，避免重复启动。
- [ ] 优先使用任务内 `research/openmaic-rebuild.yml`、`research/maths-input.txt`、`research/physics-input.txt`；可复跑 `cd /Users/dd/projects/ai-teacher-mvp && python3 /tmp/omaic27/prepare.py` 复核抽取链路，临时目录不可用时不阻塞重建。
- [ ] 配置只通过环境变量 `LLM_API_KEY` 注入；日志和记录不得包含实际密钥。

## 1. 阶段 A：原版 OpenMAIC C（必须先完成）

- [ ] 端口 `3087` 启动原版 C，使用 `research/maths-input.txt` 生成数学课；确认 `#circles`、`r=6 cm`、`θ=60°` 的内容进入生成输入。
- [ ] 使用 `research/physics-input.txt` 生成物理课；确认 heat 与 filament 两段均进入生成输入。
- [ ] 每门课记录生成结果、课程 ID、场景/页数、讲解/图示/交互、提问与恢复播放、失败/人工处理和截图/录屏/日志证据。
- [ ] 记录可复现恢复命令、运行时间、OpenMAIC commit `de331b9`、配置摘要与端口；不记录密钥。

## 2. 阶段 B：融合边界

- [ ] 建立独立 demo 适配层：首屏按当前讲稿段落定位目标并持续至段落完成；保留原版入口用于逐项对照。
- [ ] 将每段有指向性的讲解绑定到可见目标；多目标句拆成多个句子/动作；不以固定 5 秒替代讲稿/目标状态。
- [ ] 验证课堂动作时序与原版默认遮罩/清空/激光动画一致；互动页 `widget_*` 单独验收。
- [ ] 验证暂停重播当前段、追问后恢复原段、换页清理上一页高亮/激光/目标状态；当前物理 8 段 speech 无高亮、数学首段无高亮且原版约 5 秒均只作为待修复基线。
- [ ] 仅使用阶段 A 的证据填写双课对比表，逐项标记 `原版已验证`、`可复用`、`LangGraph 保留`、`未验证`。
- [ ] 对照现有 LangGraph 教学契约，确认必答门槛、评分、补救、进度与回看不被 OpenMAIC 播放状态替代。
- [ ] 只提出最小融合接口候选（输入、课堂能力、回传事件/状态、失败处理），不实现接口、不修改后端。
- [ ] 对生成失败、内容/公式失真、问答无法回写、恢复播放不可靠或导出不可复现，写清证据与暂不承诺范围。
- [ ] 不把讲稿定位、高亮绑定、在线切换、真实触摸或恢复行为写成已通过；未完成的页面验证交由 Luna 记录。

## 3. 收尾质量门

- [ ] `research/run.md` 只记录事实、观察和明确推断，保留原版先行顺序。
- [ ] 检查没有把上游源码、密钥、安装日志或临时输入复制入仓库。
- [ ] 检查本任务没有修改代码、素材、LangGraph 后端或其他文档。
- [ ] 把后续实现拆为独立任务；按用户要求完成 `task.py start` 后停在任务状态，不提交。
