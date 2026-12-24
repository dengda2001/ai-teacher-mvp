# 教材结构与来源单元（T43.1）

2026-12-24 · 实现 `app/source_units.py` · 夹具 `tests/fixtures/t43/` · 测试 `tests/test_source_units.py`

T43.1 交付原文到来源单元（source units）的对照、静态解析诊断、兼容读取测试和供 T43.2 消费的最小夹具（fixture）。本项不切换线上教学路径，不修改原教材、题目审核、评分、掌握规则、学生数据或课程库结构；新增结构通过旁路（side path）读取，旧 payload 继续可用。

## 来源链路与专用/通用路径

- 物理专用路径：`data/source/ch23.html` → `app.ch23_source.parse_ch23` / `app.seed._load_blocks`（优先 `data/lesson_struct.json`）→ `lesson_block`（`kind` 0–7，列表/表格/公式有 `payload`，但无元素定位）与独立 `visual` 表 → `repos.content.blocks/equations/visuals` → `prepare` 拼 `context_pack` → `explain_plan` / `LLMPlanner`（当前仍按 500 字符截断、最多 4 段，由 T43.2/T43.3 处理）。该路径的旧块保留列表子项，但图注与实验图不进入 `lesson_block`。
- 通用导入路径：教材 HTML → 独立导出仓库 `ai-teacher-extract/out/corpus.*` → `app.question_bank` 的 V3 审核快照 `chapter.content`（`lesson_blocks` 为整段扁平 `teaching`/`key_points` 文本，`equations`、`visuals` 分开；数学导出空题时由 `bank_maths` 从 HTML 补候选）→ `app.course_import.stage_course` 写入 `lesson_block`（`kind=2`，`payload` 为原扁平块）与 `equation`，视觉未安装 → `corpus` 同一上下文链路。数学复利块 `b7` 中列表子项粘连、上标与分数边界丢失即发生在此链路。
- 本项新增的旁路：`app.source_units` 直接读已跟踪 HTML 形成 `source-units-v1`，再用 `align_legacy` 分别对齐旧 `lesson_struct`、旧 DB `lesson_block` 行或 V3 审核快照；原文缺失/摘要不符时降级，不用扁平文本伪造 DOM。旧 payload 读取路径保持不变（`tests/test_source_units.py` 与现有 `tests/test_seed_sqlite.py`、`tests/test_course_import.py` 覆盖）。

## 输出契约

- 结构快照版本：`source-units-v1`（`app.source_units.extract_source_units` / `read_source_structure`）。
- 对照版本：`source-align-v1`（`app.source_units.align_legacy`）。
- 仅用标准库 `html.parser` 静态解析；不执行教材脚本，不写入任何数据库或审核快照。`element` 序号与现有 `app.ch23_source.Dom` / `find_all(root)` 的含文本节点遍历一致（测试逐节点核对），因此可继续与物理 `element-N` 定位衔接。

### 来源单元字段

| 字段 | 含义 |
|---|---|
| `unit_id` / `structure_path` | 稳定身份，由带 `#id` 的标签路径与同级同标签序号组成，例如 `.../section#compound[4]/div[2]/ul[1]`。展示序号（“Worked example 3”“Figure 23.1”、题号）只放在 `content.label` / `content.number` / `content.caption`，不充当身份。 |
| `kind` | `section`、`heading`、`eyebrow`、`paragraph`、`note`、`list`、`list_item`、`equation`、`figure`、`table`、`experiment`、`example`、`question`、`solution`、`block`、`option`、`resource`。 |
| `role` | `container`（容器）、`content`（正文内容）、`solution`（解答边界）或 `resource`（不可用资源）。 |
| `visibility` | `student`（学生可见正文）、`teacher`（教师解答/解析/答案）或 `unavailable`（暂不可用资源）。例题/练习容器正文只聚合学生可见题干；解答子单元为 `teacher`。 |
| `parent` / `children` | 直接所属容器与有序子单元；实验、例题、练习、解答、列表均保留边界。 |
| `target` / `anchor` | 最近章节 `section[id]` 对应的目标锚点，以及元素自身 `id`。 |
| `order` | 原文顺序（从 1 递增）。 |
| `locator` | `{path, line, column, element}`：原始相对路径、行列（1 起）和兼容遍历序号。 |
| `text` | 规范化文本。上下标保留为 `^{n}` / `_{water}` 标记；分数保留为 `(分子)/(分母)`。容器为其子单元文本聚合（例题/练习不含解答）。 |
| `content` | 按类型保存结构：标题级别、列表 `ordered/item_ids`、公式 `title/lines`、图 `caption/title/description/alt/available/media[]`（含每个素材定位与可用性）、表 `caption/headers/header_locator/header_cell_locators/rows/row_locators/cell_locators`、例题/练习 `label/number/title/source_label/solution_unit_ids`、可展开块 `summary`。 |
| `references` | 显式关联引用：`aria-labelledby`、`aria-describedby`、页内 `#anchor` 链接解析到目标单元。 |

### 原文到单元的对照表

物理实验（`data/source/ch23.html`，摘要 `eaf09806cfaf05ddffe40ac20adfd039865a684b7d9b7721399377322c18592f`，目标 `filament`）：

| 原文元素（文件行:列，元素序号） | 来源单元 | 旧 `lesson_struct` 块 | 旧导出扁平块（V3 快照） |
|---|---|---|---|
| `section#filament`（L54:1，el 457） | `section`，target=`filament`，引用 `title-filament` 标题单元 | — | — |
| `div.experiment`（L100:7，el 621） | `experiment` 容器，子单元为标题/安全须知/图/方法列表 | —（拆成独立块） | 并入 `b5` |
| `h3`（L100:31，el 622） | `heading`：`Experiment: measure the bulb’s current and voltage` | `filament:b5` 精确匹配 | `b5` 部分匹配，`unstructured_old_block`（partial，覆盖 0.6429） |
| `p.safety`（L100:90，el 624） | `note`，variant=`safety`，可见正文 | `filament:b6` 精确匹配 | 同上 |
| `figure.diagram` 内联 `svg`（L101:1 / svg L102:3，el 629/631） | `figure`，`available=true`，保留 `<title>`、`<desc>`（接线/安全上下文） | **缺失**：`source_unit_not_imported`（L101:1，el 629） | 视觉 `v4` 按目标顺序对应到该图示；无图注时正文取 SVG 标题/描述 |
| `ol.method` + 6 个 `li`（L146:1，el 722；子项 L147–152，el 724/727/730/733/736/739） | `list`（`ordered=true, item_count=6`）+ 6 个 `list_item`，父级均为列表 | `filament:b7` 精确匹配到列表单元 | 6 个子项文本被无边界拼接；`b5` 还被并入 3 个图题/SVG 文本，故只能部分匹配 |
| `figure` ×3（L61/74/87，el 513/549/585） | `figure`，保留 `<figcaption>` 图注与 SVG | 旧块路径缺失，4 个 `source_unit_not_imported` | 视觉 `v1–v3` 按目标顺序对应 |

旧 `data/lesson_struct.json` 的 7 个 `filament` 块全部精确映射到来源单元（覆盖 20/20，其中 4 个图单元未在旧块路径中）；未发现上下标标记丢失。旧路径仍可读：`seed_ch23` 仍生成 59 个 `lesson_block`、7 个 `equation`、4 个 `visual`，`repos.content.blocks` 读取结果与旧 payload 形状一致。

数学复利（`data/source/new-book/didnt check/Maths/7. financial_maths.html`，摘要 `e7cc08aa70dc6df1788725ea4814110908c2aecab6cc805aa8c0102f37f59d6a`，与 `data/pilots/financial-maths.json` 的 `sha256` 一致；目标 `compound`）：

| 原文元素（行:列，元素序号） | 来源单元 | 旧导出块（V3 快照） | 差异/诊断 |
|---|---|---|---|
| `section#compound`（L83:1，el 616） | `section`，引用 `compound-title` | — | 章节眉标/标题/导语/小节标题与“practice-heading”未进入导出块（6 个 `source_unit_not_imported`） |
| `div.card.theory > ul.key-points` + 5 个 `li`（L83:412，el 630；子项 el 631/644/654/656/658） | `list`（`variant=key-points`，5 个 `list_item`），第 2 项保留 `F = P(1 + i)^{n}` | `b7`（`key_points`）整块文本与列表单元文本归一化后精确匹配 | `unstructured_old_block`（flat_export：无元素定位、无子项边界）；`legacy_lost_markup` 丢失 `^{n}` |
| `div.equation.compact`（L83:1178，el 660） | `equation`（学生可见）：`F = Pq^{n} = P(1 + i)^{n}` | `e8`：`F = Pqn = P(1 + i)n` | 文本归一化后精确匹配，丢失 2 个上标标记 `^{n} ^{n}` |
| `article.worked-example#example-3`（L83:1261，el 667） | `example` 容器：label=`Worked example 3`、number=3，题干为 `student`，`div.worked-steps` 为 `solution`（3 个 `step` 段落 `teacher`），其后公式归入 `teacher` | `e9` 位于解答尾部 | `e9` 精确匹配但丢失 `1.04^{2}` 的上标标记；题解边界在来源单元中保持教师可见，不进学生正文 |
| `article.practice-question#wb-a2`（L83:2566，el 712） | `question` 容器：number=5、标题=“A change in the annual rate”、`source_label` 保留；`details.solution` 为 `teacher` 解答（步骤/公式/答案） | `e10`、`e11` 来自练习解答 | 两式精确匹配但分别丢失 `1.05^{3}`、`1.04^{5}`（`e11` 为 `F = 4,000(1.04)^{5}`）；旧块与公式中不保留题解边界，来源单元显式区分 |

实数导出块还暴露了分数结构丢失：整章对照时 39 条旧公式因分数被扁平拼接（如 `(F)/(1+v)` 变为 `F1 + v`）而 `legacy_equation_unmatched`，另 10 个扁平 `key_points` 块为 `flat_export`，29 个 `legacy_lost_markup`。

### 通用模板与可访问文本补充（首次独立验收后共性修复）

- 独立 `<svg>`、`<figure>`、`<img>` 与嵌入物的 `aria-label` 会进入 `content.aria_label`，并在缺少 `title`/`description`/`alt` 时作为替代文本回退；独立 SVG 因此具有可教学文本并进入默认计划，嵌入视频等不可用资源仍保留 `unknown_embed`/`dynamic_resource` 诊断与 `unavailable` 可见性，不静默消失。
- 例题识别不依赖单一 `worked` 类：`article`/`details`/`.card` 内出现 `worked-label`、`teaching-label`、`calculation-title`、`worked-title` 或标题/标签文本符合 `Worked example` / `Example N` 模板时，识别为 `example` 容器；其 `details.solution`、`worked-steps` 等仍为 `teacher` 解答边界。`quiz-inline` 等内嵌练习识别为嵌套 `question` 容器，学生在解答之后的新题干不被误标为教师内容。
- 这些规则只基于通用标签/类名与显示标签文本，不依赖章号、题号、知识点 ID 或图片名。

### 诊断代码

| 代码 | 触发条件 | 定位 |
|---|---|---|
| `source_missing` | 原文文件不存在；`status=degraded`，`units=[]` | `locator.path` |
| `source_digest_mismatch` | 原文摘要与预期不符；明确降级，不从扁平文本伪造 DOM | `locator.path` + `actual_sha256` / `expected_sha256` |
| `missing_image` | `<img>` 缺失/越出根目录；`<figure>` 无任何媒体；旧视觉资源文件不在资产清单 | 媒体或图示元素的 `path/line/column/element` + `unit_id` |
| `duplicate_anchor` | 内容区重复 `id` | 重复元素定位，并附首次出现 `first_locator`；结构路径仍唯一 |
| `unknown_embed` | `iframe` / `video` / `audio` / `object` / `embed` 或未知标签 | 元素定位 + 资源单元 |
| `dynamic_resource` | `canvas` 或含 `<script>` 的内联 SVG，无法静态呈现 | 元素定位 / 媒体定位 |
| `external_resource` | 远程 `img` 地址未纳入本地资产 | 媒体定位（warning） |
| `unstructured_old_block` | 旧讲义块为空、无法匹配、跨多个单元扁平拼接、仅部分匹配或扁平导出块 | 空/未匹配：`path` + `legacy_id` + `target`；已定位：原文单元定位 + `legacy_id` / `unit_ids` + `reason`（`empty/unmatched/partial/flattened/flat_export`） |
| `legacy_equation_unmatched` / `legacy_visual_unmatched` | 旧公式/视觉无法对应来源单元 | `path` + `legacy_id` + `target` |
| `legacy_lost_markup` | 旧文本丢失原文 `^{...}` / `_{...}` 标记 | 原文单元定位 + `legacy_id` + `detail` |
| `source_unit_not_imported` | 原文教学单元未在旧导入块/视觉中找到对应 | 原文单元定位 + `unit_id` + `kind` |
| `broken_reference` | `aria-*` 引用目标不存在 | 来源单元定位 + 目标 id |

## 干净检出输入、缺失与复现

| 输入 | 干净检出 | 说明 / 获取 |
|---|---|---|
| `data/source/ch23.html` | 已跟踪 | 摘要 `eaf09806…18592f`，与 `docs/material-audit.md` 及 V3 审核快照一致 |
| `data/source/new-book/didnt check/Maths/7. financial_maths.html` | 已跟踪 | 摘要 `e7cc08aa…f59d6a`，与 `data/pilots/financial-maths.json` 一致 |
| `data/lesson_struct.json`、`data/pilots/financial-maths.json` | 已跟踪 | 物理旧块路径与数学导入配置 |
| `data/bank-review-v3/review.sqlite`（目录 `/data/bank-review*/` 被 `.gitignore` 忽略） | **缺失** | 仅用于可选的“导入前/后”审核快照对照；按 [question-bank.md](question-bank.md) 用 `app.question_bank` 新建输出目录重建，不可覆盖旧快照。缺少时 `tests/test_source_units.py` 中对应快照用例自动跳过，其余用例与夹具不依赖它。 |
| `../ai-teacher-extract/out`（独立导出仓库，本仓库不跟踪） | **缺失** | 重建 V3 快照的导出物；如需刷新导出，须在独立仓库重新导出。本仓库的原文结构提取、对照与夹具无需该导出或任何独立仓库改动，因此无阻塞证据。 |
| 本地 `$HOME/Downloads/new book/new book` | 本机存在，仓库另有已跟踪副本 `data/source/new-book` | 重建审核快照时作为 `--books` 根目录（rel_path 与导出物一致）。 |

复现命令（仓库根目录）：

```sh
# 1) 来源单元提取（JSON 可直接交给 T43.2）
.venv/bin/python -m app.source_units extract data/source/ch23.html --root . --output /tmp/t43-ch23-units.json
.venv/bin/python -m app.source_units extract \
  "data/source/new-book/didnt check/Maths/7. financial_maths.html" --root . --output /tmp/t43-maths-units.json

# 2) 物理实验：旧 lesson_struct 对照 + V3 导出对照
.venv/bin/python -m app.source_units compare data/source/ch23.html --root . \
  --lesson-struct data/lesson_struct.json --anchor filament --target filament \
  --output /tmp/t43-physics-lesson-struct.json
.venv/bin/python -m app.source_units compare data/source/ch23.html --root . \
  --review-db data/bank-review-v3/review.sqlite \
  --chapter ch23-heating-effect-of-an-electric-current --target filament \
  --output /tmp/t43-physics-export.json

# 3) 数学复利：V3 导出对照
.venv/bin/python -m app.source_units compare \
  "data/source/new-book/didnt check/Maths/7. financial_maths.html" --root . \
  --review-db data/bank-review-v3/review.sqlite \
  --chapter didnt-check-maths-7-financial-maths --target compound \
  --output /tmp/t43-maths-export.json

# 4) 定向测试 / 全量测试 / 离线评测
.venv/bin/python -m unittest tests.test_source_units -v
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m app.eval
```

## 下一项夹具（T43.2 可直接消费）

- `tests/fixtures/t43/minimal_physics_experiment.html` + `minimal_physics_experiment.units.json`：最小物理实验（章节标题/导语、带图注图示、实验容器、安全须知、带 `<title>`/`<desc>` 的接线图、6 项有序方法列表），摘要 `9c165377…7fd4e`。
- `tests/fixtures/t43/minimal_maths_compound.html` + `minimal_maths_compound.units.json`：最小数学复利段（`ul.key-points` 5 项含上标、公式上标、Worked example 3 的题干/步骤解答边界/尾部公式、实践题 `wb-a2` 含题源、题号、解答步骤与答案），摘要 `3ae4566e…ab697e`。
- 夹具不依赖 Downloads、V3 快照、导出仓库或外部网络/脚本；两份 HTML 与预计算 JSON 均由本模块生成，`tests/test_source_units.py` 验证重新提取与提交 JSON 完全一致。T43.2 可直接读取 `.units.json` 的 `units`（按 `order`，用 `visibility`/`role` 过滤正文）、`diagnostics` 与 `source` 摘要。

交付证据边界：本次测试包含本地 V3 快照用例，未跳过；离线评测不调用真实模型。前置说明中列出的 `data/ch23_legacy.sqlite` 工作区改动与 `.idea/` 未被本项触碰。
