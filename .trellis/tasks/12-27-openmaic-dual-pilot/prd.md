# OpenMAIC 原版双课试跑与 AI 私教融合验证

## Goal

在独立分支用现有电流热效应、圆与扇形教材试跑原版 OpenMAIC，记录真实效果、交互差距和保留 LangGraph 教学决策的融合验收标准。

## Scope and requirements

### 双课与真实素材

1. **数学：圆与扇形**：`data/source/new-book/Maths/3. length_area_volume.html#circles`，固定半径 `6 cm`、圆心角 `60°`。
2. **物理：电流热效应与灯丝**：`data/source/ch23.html#heat`、`data/source/ch23.html#filament`；20 Ω、2 A、180 s 是恒阻电热元件例题，灯丝另有 1 V/0.020 A 与 4 V/0.040 A 两个工作点。
3. 试跑的 canonical 输入是任务内 `research/maths-input.txt` 与 `research/physics-input.txt`；`/tmp/omaic27/prepare.py` 只用于复核从真实教材片段抽取的临时副本。无密钥配置在 `research/openmaic-rebuild.yml`，只引用环境变量 `LLM_API_KEY`。
4. 服务端口固定为 `3087`；上游源码只使用临时目录 `/tmp/omaic27/OpenMAIC-main`，不复制入仓库。临时安装日志位于 `/tmp/omaic27/install.log`。

### 顺序与边界

- **阶段 A：先原版 C**。负责人实际运行 OpenMAIC 原版 C，分别生成/播放双课，保存真实课程 ID、日志、截图/录屏及失败信息。
- **阶段 B：独立试点适配**。保留阶段 A 原版课堂作为不可变对照，在单独的 demo/适配层修复讲稿定位与目标高亮，再评估与现有 LangGraph 教学决策、题库、评分、补救和进度状态的融合边界。
- 阶段 B 可运行独立试点适配，但不得改写或污染阶段 A 原版路径，不直接修改 LangGraph 后端；真实结果由负责人另写 `.trellis/tasks/12-27-openmaic-dual-pilot/research/run.md`。
- 用户执行分工：原版运行、代码/Git/测试、页面检查按用户指定流程执行；本任务只维护计划、记录结构和验收口径。6.3 只负责思考与代码，Luna 负责非代码/Git/测试/页面检查事项。
- 课堂约束：默认不超纲，关闭网搜、外部图片和视频；同阶段普通页可自由切换；按学生进度预生成。自动检查通过即可用，复杂图只标记建议复核，不额外设置一律人工前置；所有页面桌面/移动测试由 Luna 完成。
- Demo 修复目标：首屏按讲稿段落定位到当前讲解目标，并持续保持到该段讲完；不得用固定 5 秒作为唯一定位逻辑。原版对照保留：当前物理首屏 8 段 speech 未见高亮，数学首段未见高亮且原版定时约 5 秒；这些是待修复事实，不是已通过结论。
- 当前本机重启使用上游 `launcher/next.mjs`：`node --env-file=/Users/dd/projects/ai-teacher-mvp/.env launcher/next.mjs dev --port 3087`；不得重复启动已有服务。冷安装才使用 `npx --yes pnpm@10.28.0 install --frozen-lockfile`。

## Acceptance Criteria

- [ ] 双课均完成原版 C 实际运行；`research/run.md` 能定位端口 `3087`、版本 `de331b9`、恢复命令、输入文件、课程 ID、证据路径和真实结果。
- [ ] 数学记录明确使用 `#circles`、`r=6 cm`、`60°`；物理记录明确覆盖 `#heat` 与 `#filament`。
- [ ] `research/run.md` 明确记录输入片段完整性：数学包含圆/扇形/弓形公式与 60°/6 cm worked example；物理分开记录恒阻电热元件 20 Ω/2 A/180 s 例题，以及灯丝 1 V/0.020 A、4 V/0.040 A 两个工作点。
- [ ] 原版阶段与融合阶段分栏，先原版后融合；所有未运行或无证据的结论标为未验证。
- [ ] 形成双课对比表：内容保真、交互、问答/恢复、测验/评分、进度/补救、导出/复现、失败边界。
- [ ] 明确可复用的 OpenMAIC 原版课堂能力，以及必须由 LangGraph 保留的教学控制面。
- [ ] 独立试点适配完成后，原版路径仍可独立打开并作为对照；首屏定位、段落持续、高亮清理和恢复行为均有可复现记录。
- [ ] 后续生成验收（仅物理副本）：每段有指向性的讲解均绑定至少一个可见目标；一句涉及多个目标时拆句/拆动作；暂停可重播，追问结束可恢复原段，换页清除上一页目标状态。当前不得声称已实测通过。
