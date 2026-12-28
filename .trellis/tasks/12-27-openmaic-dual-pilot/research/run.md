# OpenMAIC 双课原版 C 运行记录

> 本文件是双课原版 C 的实际运行记录。`research/openmaic-rebuild.yml`、`research/maths-input.txt`、`research/physics-input.txt` 是仓库内无密钥重建材料；`/tmp/omaic27` 仅是当次运行的临时 staging，不是硬依赖。两课均已完成 3/3；融合与 LangGraph 尚未接入。

## 固定运行上下文

- 上游临时目录：`/tmp/omaic27/OpenMAIC-main`
- 上游安装日志：`/tmp/omaic27/install.log`
- 上游源码快照：`de331b9`
- 服务端口：`3087`
- 密钥约束：`openmaic.yml` 只引用 `${LLM_API_KEY}`；本文件及仓库不得记录密钥值。
- 仓库内重建配置：`research/openmaic-rebuild.yml`（启动前复制到上游 checkout 的 `openmaic.yml`，或按同内容配置）。
- 仓库内重建输入：`research/maths-input.txt`、`research/physics-input.txt`；优先使用它们，不依赖 `/tmp/omaic27/maths.txt`、`/tmp/omaic27/physics.txt`。
- 复跑准备命令（在仓库根目录执行）：

  ```bash
  cd /Users/dd/projects/ai-teacher-mvp
  python3 /tmp/omaic27/prepare.py
  ```

  `prepare.py` 从仓库真实教材读取片段并写到 `/tmp/omaic27`；输入不是整本教材上传。该命令用于复核抽取链路，若临时目录不可用，可直接使用本任务 `research/` 下的重建配置和输入。
- 服务重启命令（在上游临时 checkout 执行；不要启动重复进程；密钥从已有环境文件注入）：

  ```bash
  cd /tmp/omaic27/OpenMAIC-main
  node --env-file=/Users/dd/projects/ai-teacher-mvp/.env launcher/next.mjs dev --port 3087
  ```
- 冷安装（仅在构建依赖不存在时执行，勿在已有服务运行时执行）：

  ```bash
  cd /tmp/omaic27/OpenMAIC-main
  npx --yes pnpm@10.28.0 install --frozen-lockfile
  ```
- 导出包恢复：启动同版本 OpenMAIC 后，在网页导入对应 `.maic.zip`；CLI 帮助未提供 `import` 子命令，不记录不存在的 CLI 恢复命令。

## 输入完整性核对（运行前事实）

### 数学

- 源：`data/source/new-book/Maths/3. length_area_volume.html#circles`
- canonical 输入：`research/maths-input.txt`；临时复核副本：`/tmp/omaic27/maths.txt`
- 片段包含：扇形定义与弧长/面积公式；半径 `6 cm`、圆心角 `60°` worked example；三角形面积 `9√3 cm²`；小弓形面积 `6π − 9√3 ≈ 3.26 cm²`。
- 生成约束：一对一中文微课、3 个场景、无外部图片/搜索/视频/多角色讨论；交互参数 `10°–170°`，默认 `r=6 cm, θ=60°`。
- 完整性状态：已从 `prepare.py` 产物读取并覆盖目标片段；原版已完成生成与导出，未传原教材 SVG，仅传原教材文字节选。

### 物理

- 源：`data/source/ch23.html#heat`、`data/source/ch23.html#filament`
- canonical 输入：`research/physics-input.txt`；临时复核副本：`/tmp/omaic27/physics.txt`
- 片段包含：恒阻电热元件 20 Ω、2.0 A、180 s 例题（40 V、80 W、14,400 J）；灯丝另有 1 V/0.020 A 与 4 V/0.040 A 两个工作点（50 Ω、100 Ω）及升温导致电阻增大、I–V 曲线弯曲的解释。
- 生成约束：一对一中文微课、3 个场景、无外部图片/搜索/视频/多角色讨论；包含电流滑块和灯丝对比讲解。
- 完整性状态：已从 `prepare.py` 产物读取并覆盖目标片段；原版已完成生成与导出，未传原教材 SVG，仅传原教材文字节选。

## 实际运行条目

### Math / `r=6 cm, θ=60°`

- run_id / 时间 / 负责人：`run-s7lmrcUTLLJAbgB9` / 2026-12-27 / 负责人运行
- 启动与恢复命令：`node cli/openmaic.mjs runs show run-s7lmrcUTLLJAbgB9`；不可重发。服务重启见上文 launcher 命令
- 课程 ID / 状态 / URL：`stage-hhTIDzYony6b`；已完成 `3/3`；[数学课堂](http://127.0.0.1:3087/classroom/stage-hhTIDzYony6b)
- 真实观察：原版生成 1 张讲解 + 2 个互动；第 3 页为互动挑战，不是正式判题。第一页观察到 6 次 spotlight、1 次 laser。
- 输入与边界：使用原教材文字节选，未传原 SVG；未接 LangGraph。课堂导出不是融合验证。
- 导出证据：[maths.html](../../.runtime/openmaic-dual-pilot/maths.html)、[maths.maic.zip](../../.runtime/openmaic-dual-pilot/maths.maic.zip)；新实例可用网页导入 `.maic.zip` 恢复
- 证据路径：CLI `runs show` 输出；能力接口 `GET http://127.0.0.1:3087/api/v1/capabilities` 返回 HTTP 200
- 结论标签：原版已验证生成与导出；LangGraph 融合未验证

### Physics / `heat + filament`

- run_id / 时间 / 负责人：`run-kbadF8_f_K98E4lt` / 2026-12-27 / 负责人运行
- 启动与恢复命令：`node cli/openmaic.mjs runs show run-kbadF8_f_K98E4lt`；不可重发。服务重启见上文 launcher 命令
- 课程 ID / 状态 / URL：`stage-SZGeo8sTmuPI`；已完成 `3/3`；[物理课堂](http://127.0.0.1:3087/classroom/stage-SZGeo8sTmuPI)
- 真实观察：原版生成 1 张讲解 + 2 个互动；第 3 页为互动挑战，不是正式判题。第一页只有 8 次 speech，没有高亮；第二页出现 widget 动作。
- 输入与边界：使用原教材文字节选，未传原 SVG；未接 LangGraph。20 Ω/2 A/180 s 恒阻电热元件与 1 V/0.020 A、4 V/0.040 A 灯丝工作点在输入中分开。
- 导出证据：[physics.html](../../.runtime/openmaic-dual-pilot/physics.html)、[physics.maic.zip](../../.runtime/openmaic-dual-pilot/physics.maic.zip)；新实例可用网页导入 `.maic.zip` 恢复
- 证据路径：CLI `runs show` 输出；能力接口 `GET http://127.0.0.1:3087/api/v1/capabilities` 返回 HTTP 200
- 结论标签：原版已验证生成与导出；LangGraph 融合未验证

## 讲稿定位与高亮修复基线（待修复）

- 物理原版首屏观察：8 段 speech 均未见高亮目标。
- 数学原版首段观察：未见高亮目标；原版定时约 5 秒，不能作为独立 demo 的唯一定位逻辑。
- 阶段 B 允许在独立 demo 适配层修复，阶段 A 原版路径必须保留作对照。
- 待验收规则：首屏按当前讲稿段落定位并持续至该段讲完；每段有指向性讲解绑定可见目标；多目标拆句/拆动作；暂停重播、追问恢复原段、换页清除上一页目标状态。
- 当前状态：未实测通过；在线场景切换、全部段落定位、真实触摸和恢复行为仍需 Luna 页面验证。
- 原版动作基线（固定 `de331b9`）：ActionEngine spotlight 默认遮罩 `0.5`；SpotlightOverlay 遮罩收拢 `0.6s`，边框 `0.05s` 延迟、`0.5s` 动画；最近一次 spotlight/laser 后 `5s` 清空。Laser 原版移动到目标并脉冲；互动页 `widget_*` 动作另算。源码链接见 [ActionEngine](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/action/engine.ts)、[timing](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/choreography/timing.ts)、[SpotlightOverlay](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer/src/effects/SpotlightOverlay.tsx)、[LaserOverlay](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer/src/effects/LaserOverlay.tsx)。
- 历史对照：既有 focus 演示曾使用 `.42` 遮罩/整段持续高亮；本记录不把它们当作 OpenMAIC 原生规范。两份原版导出与两份 focus 导出均保留，Demo 本轮不改。

## OpenMAIC 原生动作规范（只读源码，供后续验收）

以下结论来自上游固定快照 `de331b9dcccf62d51475637292b091ef61f2c6c3` 的只读源码；本轮没有修改上游或两份 Demo，也没有运行 Demo。链接均固定到该快照，避免随主分支漂移。

- **slide action 顺序与目标**：[`slide-actions/system.md` L45-L46](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation/templates/slide-actions/system.md#L45-L46) 要求 spotlight 先于对应讲解文本；L52-L65 规定 `elementId` 必须来自元素清单，单个 spotlight 只能聚焦一个元素；L67-L77 将 laser 定义为短暂强调，较长讲解用 spotlight；L169-L180 要求每个 spotlight 配对应文本、禁止无效 ID，不使用 timestamp/duration 字段。
- **互动页四类 widget 语义**：[`interactive-actions/system.md` L54-L70](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation/templates/interactive-actions/system.md#L54-L70) 只允许 `widget_highlight`（让学生注意可见控件/显示/关键视觉元素，`target` 必填）、`widget_setState`（演示 widget 的有意义状态，`state` 必填）、`widget_annotation`（给特定元素加简短说明标签，`target` 必填）和 `widget_reveal`（在建立上下文后显示隐藏内容，`target` 必填）；互动 action 不得输出 slide-only 的 `spotlight` 或 `laser`。对隐藏目标，按 [`interactive-actions/system.md` L84-L89](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation/templates/interactive-actions/system.md#L84-L89) 的 reveal 顺序，先让目标可见，再在后续需要时 highlight/annotation；不能用 slide 聚光替代 iframe widget action。
- **widget 时序含义**：[`timing.ts` L57-L58](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/choreography/timing.ts#L57-L58) 的 `WIDGET_MS=300` 是 widget action 之间等待状态传播的缓冲；[`engine.ts` L881-L910](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/action/engine.ts#L881-L910) 每类 action 发送 iframe 消息后 `delay(WIDGET_MS)`。它不是 widget CSS/动画的持续时长，也不能据此声称动画完成。
- **slide 播放与清空**：[`engine.ts` L239-L290](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/action/engine.ts#L239-L290) 将 spotlight/laser 作为 fire-and-forget，并单独分发四类 widget action；[`engine.ts` L314-L338](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/action/engine.ts#L314-L338) 每次 spotlight/laser 重置清空计时器，`dimOpacity` 未提供时实际播放默认 `0.5`，并在 `EFFECT_AUTO_CLEAR_MS` 后清空；[`timing.ts` L17-L18](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/lib/choreography/timing.ts#L17-L18) 为 `5000ms`。
- **`.5` 与 `.7` 的边界**：[`SpotlightOverlay.tsx` L81-L82](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer/src/effects/SpotlightOverlay.tsx#L81-L82) 的 `options?.dimness ?? 0.7` 是 renderer 未传 options 时的 fallback；不能把它误写成 ActionEngine 实际播放默认值，后者是上条所述的 `0.5`。
- **原生视觉动画**：[`SpotlightOverlay.tsx` L123-L130](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer/src/effects/SpotlightOverlay.tsx#L123-L130) 的遮罩目标收拢动画为 `0.6s`；L151-L163 的边框为延迟 `0.05s`、动画 `0.5s`。[`LaserOverlay.tsx` L19-L39](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/renderer/src/effects/LaserOverlay.tsx#L19-L39) 从画布外移动到目标，入场移动 `0.5s`、透明度 `0.15s`，L43-L50 的脉冲为 `1.5s`、`repeatDelay=0.3s`；这些是渲染动画参数，不是 WIDGET_MS。
- **教材交互来源边界**：物理原教材 `data/source/ch23.html#heat` 未提供 range 滑块；电流滑块来自任务输入/生成课堂要求。数学原文 [`3.%20length_area_volume.html`](../../../data/source/new-book/Maths/3.%20length_area_volume.html) 已有 `sectorR`/`sectorA`：源码 L193 的 range 是半径 `1–12`、步长 `0.5`，角度 `10–180`、步长 `5`，L466-L474 负责联动图形和指标；任务输入另要求角度 `10–170`、步长 `1` 及联动，属于 OpenMAIC 生成课堂的输入约束，不应倒写成原教材事实。详细区分见[滑块来源记录](slider-origin.md)。

以上仅作为后续实现/验收标准：应分别核对 widget 四类消息、slide-only 禁止项、reveal 后再高亮、`.5`/`.7` 区分、5 秒清空和动画参数；当前没有新增通过结论。

## 双课融合对比（阶段 A 完成后填写）

| 维度 | 数学原版事实 | 物理原版事实 | LangGraph 保留/融合结论 |
| --- | --- | --- | --- |
| 内容保真 | 已生成，文字节选，未传 SVG | 已生成，文字节选，未传 SVG | 待评估 |
| 场景与互动 | 1 讲解 + 2 互动；第 3 页非正式判题 | 1 讲解 + 2 互动；第 3 页非正式判题 | 待评估 |
| 问答/恢复 | 原版导出已保存；LangGraph 未接 | 原版导出已保存；LangGraph 未接 | 待评估 |
| 测验/评分 | 待运行 | 待运行 | LangGraph 评分与门槛不替换 |
| 进度/补救/回看 | 待运行 | 待运行 | LangGraph 保留 |
| 导出/复现 | HTML/ZIP 已保存，可网页导入 ZIP | HTML/ZIP 已保存，可网页导入 ZIP | 待评估 |
| 失败边界 | 待运行 | 待运行 | 未验证项不得承诺 |

## 页面验证（Luna）

- 桌面端：数学、物理原版课堂首屏渲染均成功。
- 窄屏：数学原版首屏缩小，无明显遮挡；物理原版窄屏验证未完成。
- 在线课堂：场景切换与交互滑块尚未核实；窄屏存在原版播放课堂启动遮罩，真实触摸操作尚未验证。
- 离线 HTML：两课离线页面已验证程序触发 `input/change`。
  - 物理：电流 `1 → 1.05 A` 后更新为 `21.0 V`、`22.1 W`。
  - 数学：角度 `60 → 61°` 后更新弧长 `6.39 cm`、扇形面积 `19.16 cm²`。
- 导出包：`maths.maic.zip` 与 `physics.maic.zip` 均通过 `unzip -t`。
- 结论标签：桌面首屏已验证；数学窄屏首屏已验证；物理窄屏、在线切换/滑块、真实触摸仍为未验证。

## 离线 focus/遮罩演示检查

- 检查命令：在 `/tmp/omaic27/OpenMAIC-main` 执行 `node check-all-focus.cjs`；未启动重复服务。
- 结果：脚本成功生成两份 focus 演示 HTML，并输出 physics 9 个 focus 结果（末项为空）和 maths 8 个 focus 结果（末项为空）；结果中的 `mask-text_*` / `mask-latex_*` 标识可用于后续目标绑定检查。
- 新增证据（不覆盖原版导出）：[physics-focus.html](../../.runtime/openmaic-dual-pilot/physics-focus.html)、[maths-focus.html](../../.runtime/openmaic-dual-pilot/maths-focus.html)。
- 该脚本结果仅证明离线演示文件生成成功；讲稿定位、持续高亮、暂停/追问恢复和换页清理仍未声称通过。

## Focus 适配重跑记录

- 适配脚本：仓库内 [`scripts/openmaic_demo_focus.py`](../../../../scripts/openmaic_demo_focus.py)，作用于 `/tmp/omaic27/OpenMAIC-main`。
- 绑定策略：两课使用固定讲稿 ID 逐段人工绑定目标；不是全局自动匹配。适配重跑两次，未发现绑定冲突。
- 重建与导出：在上游 checkout 重跑 `node scripts/build-standalone-player.mjs` 后，再导出 `maths-focus.html` / `physics-focus.html`；新 focus 文件不覆盖独立原版对照包。
- 离线加速播放：物理共 8 个不同目标，数学共 7 个不同目标（数学开头两段共用标题）；播放结束后目标状态清空。
- mask 保持：离线两课均保持；在线物理观察到 `1.5s`、`6.9s` mask 均保持。
- 数学在线状态：首次上线测试停在待播态；等待并点击后，`1.5s`、`6.9s` 均保持 `mask-text_1VnBxZMJ`，标题高亮已显示；在线后续段落尚未完整验证，不将整课记录为通过。
- 证据链接：[physics-focus.html](../../.runtime/openmaic-dual-pilot/physics-focus.html)、[maths-focus.html](../../.runtime/openmaic-dual-pilot/maths-focus.html)；原版对照仍保留：[physics.html](../../.runtime/openmaic-dual-pilot/physics.html)、[maths.html](../../.runtime/openmaic-dual-pilot/maths.html)，以及对应 `.maic.zip`。
