# MAIC-15A 物理 heat 试点验收记录（脱敏）

日期：2026-12-29。范围：只改 MAIC15 试点链路（`scripts/openmaic_pilot.py` + `app/openmaic_conversion.py` 编译结果），新增独立讲稿生成模块；rollout/authoring 与数学、化学仍走旧链路。所有产物在 `data/openmaic.local/maic15-script/`（`*.local` 已忽略，不提交）；旧 `data/openmaic.local/maic15/preview.json` 保持不动。

## 实现

- `prompts/openmaic/teacher_script/system.md`：按 OpenMAIC 原版 `slide-actions` / `interactive-actions` 与 `speech-tts-readability` 规则写英文教师讲稿（单教师口吻、同课连贯、先抛问题后回收、不复读原文、画面动作先指后讲）。
- `app/openmaic_teacher_script.py`：每个知识点一次 LLM 调用，一次生成该知识点 intro / simulation / reading / practice 四类场景的 speech 与视觉动作；带全课知识点大纲、当前位置、上一知识点结论和下一知识点标题。严格校验：native 场景校验、场景专属动作白名单、锚点/隐藏目标/reveal 顺序、变量范围、TTS 可读性、禁 HTML/中文/学生台词/无依据表扬、原文逐字复读相似度筛查；自动重试最多 2 次并回传校验错误；失败按知识点回退旧模板并报告。累计缓存、逐次 ledger、峰值预算上限 0.80 CNY（含前两轮重试尝试的累计）。
- `scripts/openmaic_pilot.py`：新增 `teacher-script` 子命令；`compile_course` 可选收集 narration 选择器；输出 `preview.json` / `preview-report.json`，`course.teacher_script[target]` 分开保存 `source_refs`（原文，含 scene）、`visual_actions`（屏幕动作）、`speech_units`（独立口述）、`question` / `understand`（预期理解）。
- 知识点与例题拆分（`teacher-script` 模式）：`app/openmaic_conversion.py` 开启 `split_practice=True` 时，按 source item 的 `example`/`practice` 锚点把 section 直接子块分成两组：reading 页只保留知识点正文（含标题/要点/公式/表格），practice 页单独放 worked example 与练习卡片；答案仍按私有节点排除，不进入学生 HTML 与生成器上下文。rcd 与 formula-sheet 无例题/练习，仍只有 intro+reading。旧 `offline`/`generate` 模式默认不拆，保持原样对照。
- `tests/fixtures/openmaic_scenes/physics_heat.annotations.json`：重做电热互动组件（学英文界面）：双滑块（I 0.5–5 A 默认 2，R 5–50 Ω 默认 20）、实时 P–I 曲线（当前 R 的抛物线 + 实时工作点）、参考读数虚线（初始 2 A / 20 Ω → 80 W，800 J）、10 s 累计电热 W = Pt、相对参考倍数、加热强度示意条（标注非温度）、`Pin reference` 按钮；变量名与原核心 target id 保持不变，新增 `#power-chart/#power-curve/#power-point/#reference-line/#heat-glow/#pin-reference` 等 target；`widgetConfig.description` 写明全部元素供生成器使用。
- `tests/test_openmaic_teacher_script.py`：13 项测试覆盖上下文、practice 场景、校验拒绝项、渲染、缓存续跑、失败重试反馈、预算上限、局部回退、pilot 接入与旧输出保留；`tests/test_openmaic_conversion.py` 新增拆分练习页测试。

## 命令与结果

```text
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_openmaic_teacher_script
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.openmaic_pilot teacher-script
node scripts/openmaic_runtime.mjs data/openmaic.local/maic15-script/preview.json data/openmaic.local/maic15-script
node /tmp/maic15_script_check.mjs data/openmaic.local/maic15-script
```

- 全量 unittest：637 项全部通过（含 OpenMAIC 专项 90 项）。
- `teacher-script`：物理 heat 10 个知识点全部 `generated`（0 fallback）；拆分后输出 29 个场景（intro 10、reading 10、practice 8、simulation 1），全部通过 native `_validate_scene`；多次重试/重建累计峰值 1.269 CNY，最终 10 份脚本按实际 usage 的峰值合计 0.182 CNY。
- Runtime 导入：物理课导入成功（`runtime.json` 记录 id/restored id 与 29 段映射），课堂地址 `http://127.0.0.1:3091/classroom/0b7c3e7b-64e6-4f3b-b839-73f95719faf2`。
- 浏览器桌面核查（1440×960，Chrome；Playwright 脚本 `/tmp/maic15_script_check.mjs`）：
  - 初始：P=80 W、W=800 J、vs reference 1.00×、曲线起点、工作点 (248.0, 180.2)、参考线 y=180.2。
  - 拖动电流 2→1.5 A：P=45 W、W=450 J、0.56×、工作点移动、glow 19%。
  - 电阻 20→25 Ω：P=56.25 W；Pin reference 后 1.00×，参考读数更新。
  - 播放生成动作：`SET_WIDGET_STATE` 先回 2 A / 20 Ω，随后设到 4 A → 320 W / 3200 J；`REVEAL_ELEMENT` 后 `#power-formula` 可见；页面无 JS 错误。
  - reading 场景：只含知识点正文，不含 `Worked example`；生成讲稿在字幕显示，锚点 `widget_highlight` 生效。
  - practice 场景（第 4 页）：单独显示 `Worked example 1` 与练习卡片，答案未泄露（无 `SECRET`）；生成讲稿先讲例题思路再邀请学生作答；锚点高亮生效。
  - 截图：`data/openmaic.local/maic15-script/check-*.png`（intro、simulation-initial、simulation-dragged、simulation-action-4a、simulation-action-formula、reading、practice、mobile-simulation）。
- 移动端（390×844）：OpenMAIC 移动课堂沿用原生「整页缩放 iframe」方式，截图可见组件完整无横向溢出，但整体字号偏小；待 15B/Luna 页面检查决定是否接受或另做移动端适配。
- 边界：所有生成结果仍为 `preview` / `unreviewed`，未审核、未发布、未分配学生；生成讲稿里是否完全满足教师听审（开场/机制/实验/公式/例题）仍需人工复核。

## 15A 工程收尾补充（2026-12-30）

- 本轮最终物理 heat 预览为 29 个场景：10 intro、10 reading、8 practice、1 simulation；生成结果 10/10，fallback 0。
- 回归命令：`.venv/bin/python -m scripts.openmaic_pilot revise-heat` 成功；`.venv/bin/python -m unittest -v tests.test_openmaic_teacher_script tests.test_openmaic_conversion tests.test_openmaic_scenes` 为 28/28 OK。
- 新增回归覆盖不完整批次不得覆盖旧预览、离线修订保留非 heat 已验证内容、不得宣布课程/替学生回答实验；相关 comparison 仅作本地教师审阅材料。
- 真实教师评课、开场/机制/实验/公式/例题盲听和“不像念稿”判断尚未完成，明确留给 MAIC-15C；本记录不伪造人工结论。
