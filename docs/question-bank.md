# Teacher review bank · 2026-12-21

The offline bank is a private review snapshot. It contains answers. Keep it outside the student frontend, live databases, Git and retrieval indexes. The local build writes an index and one static page per chapter. Opening a reference answer only expands escaped text. Check original graphics, tables and formula layout in the source before approving any item.

## Rebuild

Run from the MVP root with a new output directory each time. The source root must directly contain the HTML files, Maths and Chem.

```sh
.venv/bin/python -m app.question_bank \
  --books "$HOME/Downloads/new book/new book" \
  --export ../ai-teacher-extract/out \
  --output data/bank-review-next
```

The importer reads corpus.jsonl and opens corpus.sqlite read-only. It never executes source JavaScript. A matching relative path links a source to the export. Only the locally mirrored ch23 source was independently hash-checked against this repository. Other source checksums identify this snapshot and do not prove export freshness. Refresh the export if a source revision changes.

- `index.html` opens the teacher directory. Numbered pages are snapshot-local.
- `manifest.json` maps relative paths, SHA-256, duplicate aliases, unnumbered and combined Physics files, missing files and review counts. Physics numbers 9–14 lack explicit filenames. Heat and optics files use names without numbers. Verify coverage against a syllabus before calling these chapters absent.
- `review.sqlite` keeps chapter content and per-question candidates. Join on chapter_id, never printed numbers alone. Content includes KP, examples, lesson blocks, equations and visual references. Asset paths refer to the extract output. Keep the source folder and export available.
- Each original item retains its export ID, raw payload and extracted scoring data. Supplementary cards have a chapter-scoped source locator. Physics element positions are one-based DOM order within the hashed revision. No automatic publication or approval occurs. Records missing an export are listed for reconciliation.

## Reconciliation

| Subject | Existing after dedup | Supplementary | Pending |
|---|---:|---:|---:|
| Physics | 352 | 226 | 578 |
| Maths | 298 | 251 | 549 |
| Chemistry | 134 | 15 | 149 |
| Total | 784 | 492 | 1,276 |

The 802 original questions include a duplicate 18-question real numbers chapter. All 19 zero-question exports produced supplementary candidates. Each record has text for the stem and answer. Cards can represent several subquestions or share context. Unique record IDs do not imply distinct skills or independent assessments. The supplement handles only zero-question exports. Partially extracted chapters can still have missing cards.

16 chapters triggered the worked-example count check. 106 records triggered written-part checks, 85 matched drawing verbs and 113 had linked visual records. Flags overlap and use heuristics. For example, ch23 Q11 asks to state a numerical current. A flag needs human interpretation. Eight ch23 numerical specs differ from the existing seed by value, unit, precision or field list. The extracted Q13 value is 230 with unit slash, while the seed expects 50 A. Keep the raw spec as evidence only.

## Release boundary

For ch23 the live seed retains original item IDs and retires the drawing Q05. An automatic seed-enabled service startup applies a targeted correction to the original seeded version in existing databases. The original answer history is unchanged. New selections offer 13 practices. The filament threshold now uses one valid first attempt, 2/3. It measures the remaining task only. Old checkpoints can still display a retired question, but new submissions to it receive no credit. This does not retrospectively change past grades. Q06, Q13 and Q21 include written fields. For existing original v1 imports the repository supplements the rubric when reading the item, preserving stored versions and answer history. Calculation is one unit, with each written response worth one further unit. Q21 requires two distinct reasons. Blank responses receive zero. An unavailable text judge leaves submitted explanations pending review. This change does not publish any pending bank proposals.

See [pilot rubrics and import notes](bank-pilot.md) for three draft transfer checks and adjacent chapters. ch22 and ch24 have only been imported into staging. No additional live chapter, lesson or progress data was created. Content relationships to verify include ch22 resistance before ch23 heating, and current/voltage/resistance before ch24 circuit analysis. Teacher review and independent pretests and delayed tests remain open.

## V2 review snapshot · 2026-12-22

Open the local file `data/bank-review-v2-final/index.html` for chapter coverage or `issues.html` to inspect flags across subjects. The same build command now produces V2 in a fresh directory. The old snapshot does not change. The builder publishes its directory only after the database, manifest and pages have been generated.

| Subject | Practice candidates | Original examples | Recovered examples | Total examples |
|---|---:|---:|---:|---:|
| Physics | 578 | 150 | 90 | 240 |
| Maths | 549 | 42 | 103 | 145 |
| Chemistry | 149 | 46 | 21 | 67 |
| Total | 1,276 | 238 | 214 | 452 |

All 16 previously flagged chapters yielded worked examples. Registration of graphics and tables records their location, including which side of a worked example contains a visual. Supplementary element indices use one-based traversal in `find_all(root)`, including text nodes. Images and tables still require inspection against the source.

### Data contract and selection

- `skill` contains 605 canonical export sections plus 38 nested formula-practice anchors. These 643 records include headings and tools. They do not count verified teaching objectives.
- `candidate.section_id` and `worked_example.section_id` capture location. The nearest enclosing source section provides the fallback for missing export links. `skill_id` is a suggested teaching link. 1,032 exercises have one. The 244 exercises tied to general collections require a teacher to identify the target. A worksheet title alone supplies no skill evidence.
- `skill_coverage` counts example and exercise candidates separately. 367 section suggestions have both. A teacher can follow numbered links from the coverage table. Examples are excluded from the practice table. The three ch23 practice anchors, drawing exclusion, written scoring requirements and shared 4.3 kWh exposure family are recorded in `candidate.teaching`. These are review constraints only. No live selector reads this snapshot.
- `proposed_part` has 1,517 pending rows. 148 exercises have multiple proposals. Other exercises retain a single review row, which can represent an unresolved compound question. For ch23 Q06, Q13 and Q21, review the separate calculations and explanations. Q21 requires two distinct reasons. Matching a numbered subpart does not certify the reference answer.
- `candidate.numeric_audit` preserves extracted values, reproducible simple calculations, warnings and applicable ch23 seed values. The analyzer checked 249 expressions across 168 exercises. It does not validate other expressions, convert units or generate scores. 229 exercises have at least one numeric review flag, including 6 with a suspected operand used as the answer. For Q13 the exported 230 and the seed's 50 A illustrate why these fields remain separate.

The review bank is read-only in the generated pages. There is no teacher approval or write-back action. A missing flag never certifies correctness. New content, scoring proposals and knowledge links require review before deployment.

## V3 review snapshot · 2026-12-22

Open `data/bank-review-v3/index.html` for the local teacher view or `data/bank-review-v3/issues.html` to filter by review flag. Each suggestion has a source. These additions do not write skill assignments, scores or approval states. All 1,276 exercises and 452 examples remain under review.

- 244 exercises lacked a specific skill. Chapter-specific stem cues suggested one or two skills for 141 exercises. For the remainder, subagents reviewed prompts against the chapter's skill list and proposed 84 more links. 19 remain unclassified. A rule's rank orders candidates, and does not measure probability. No human accuracy measurement is available.
- `skill_suggestion` separates rule and agent proposals. The importer rejects an agent annotation with a changed stem digest, conflicting proposal, cross-chapter target or collection anchor. The skill coverage view intentionally ignores suggestions.
- `rubric_suggestion` contains 284 evidence excerpts for 157 candidates. Each points to an existing proposed part. Sources include 79 solution steps, 204 part references and one result matched to an explicit numeric rule. These support teacher review only. A matching quote cannot guarantee a correct marking scheme.
- Local annotations are excluded from Git. Passing no annotation files builds a rule-only snapshot. To reproduce the assisted version, keep both local files and use a fresh output path.

```sh
.venv/bin/python -m app.question_bank \
  --books "$HOME/Downloads/new book/new book" \
  --export ../ai-teacher-extract/out \
  --annotations data/bank-review-annotations/maths.json data/bank-review-annotations/science.json \
  --output data/bank-review-next
```

### Live numeric input

The API validates every numeric field before entering the graph. It accepts a bounded arithmetic expression, optional recognised trailing unit and certain simple prefixes or consistent equalities. A missing unit uses the field's unit. An unsupported expression or incompatible unit returns an editable field error. A valid expression with an incorrect result counts as a submitted attempt. The original strings reach teacher feedback. The parser does not evaluate free-form derivations with arbitrary prose or units on every operand. The frontend mock implements only basic arithmetic and units for its R, P and W fixture. The live API and development teacher share the full Python scorer.

## Cross-subject grading and pending drafts

Use the [multipart contract](contracts.md) for new item versions. Legacy imported calculations and written supplements remain in `data/rules/practice.json`. Source references and review flags live in `parts.json` and `constraints.json` in the same directory.

To request one draft from the configured model, use a candidate ID from the review database. The command sends the subject, question and reference answer to the provider and may incur charges.

```sh
.venv/bin/python -m app.bank_draft data/bank-review-v3/review.sqlite "$CANDIDATE_ID"
```

The database is opened read-only. The command prints a pending proposal with the candidate ID, source location, chapter hash and exact quotes for each part. Missing evidence or unsupported material yields an issue for review. Check coverage, marks, units, acceptable equivalents and student-facing labels before approval. Matching quotations alone cannot establish correctness. No generated proposal is published automatically. The legacy bootstrap still seeds the physics pilot. Additional chapters can be staged from the review database.

## Chapter import and isolated rehearsal

The importer reads a V3 review snapshot and a chapter plan. The plan binds a chapter ID and source SHA-256 to a subject, chapter order, teachable anchors, prerequisites and multipart scoring specifications keyed by source locator. The original textbook order determines the teaching sequence. Prerequisites are documented for review and do not enforce a student gate.

To stage a draft, pass an existing **disposable copy** of an initialized course database as the final argument.

```sh
.venv/bin/python -m app.course_import data/bank-review-v3/review.sqlite data/pilots/financial-maths.json /tmp/course-copy.sqlite
```

The write is a single transaction. Existing chapter codes are rejected. The new chapter remains draft; every usable version runs the same `import-review-v1` checks. Clean versions are recorded auto-approved (`status=4, is_current=1`) while exceptions stay `pending_review` (`status=3, is_current=0`) and the return value reports `review.auto_approved` / `review.pending_review`. Because the chapter is still draft, nothing is visible to students until it is published. No student progress or credits are written. Review the unplaced list and pending visuals. The importer currently maps text blocks and plain equations and does not install visual assets or publish lessons.

When an export or review snapshot has no `lesson_blocks` for some knowledge points (observed in 17/49 chapters, including several physics, mathematics and chemistry templates), `read_course`/`stage_course` now synthesize generic legacy-compatible `lesson_block` rows from T43.1 source units for the missing targets only: student-visible teaching content outside example/question/solution containers, preserving source locators in `payload` and `source_origin="source-units-fallback"`. Existing exported blocks are never replaced; missing knowledge-point titles/ordinals fall back to source/section order; blocks or equations referencing an unknown knowledge point are skipped and reported in `unplaced_content`. No chapter-specific rules or automatic publication are added, and the source digest still has to match the plan. Example: `tests/test_source_import.py` and `tests/test_course_import.py`.

To repeat the isolated rehearsal, run the following command with the local V3 snapshot available. The integration case skips when this ignored local file is absent.

```sh
.venv/bin/python -m unittest tests.test_course_import -v
```

Financial Maths has 14 sections, 10 teaching points, 10 worked examples, 21 practice candidates and 63 equations. All 20 usable staged versions pass deterministic checks; the test enables 10 worked examples and 10 exercises in a temporary database only. It skips the examples after checking their delivery and submits 15 numerical expressions plus one written series. The numerical grader runs normally. The written judgment is stubbed and the teacher uses local development components. The remaining 11 exercises include one exam question without a skill mapping. The payment timeline graphic awaits asset integration. Published student content is unchanged.

## 教材图表与动画核对

在本机打开新建审核目录的 index.html，进入章节后选择「图示与动画」。审核页列出原文和导出文件中的图片、SVG、画布和视频数量、原文行号及异常文件。点击「在原教材中查看图表和动画」可在独立窗口使用原教材的播放、拖动和参数控件。链接指向构建时的本地文件，移动教材后需要重新生成审核页。

导入器只检查静态结构。它标记丢失的依赖、媒体数量差异和独立 SVG 的属性大小写或尺寸异常。画布依赖绘制脚本，数量相同也可能空白。核对时应实际操作播放、暂停、复位与拖动，并在手机和电脑上检查坐标轴、图例、按钮及底部标注。审核页本身不执行教材脚本，未核准的原始教材及答案不进入学生课堂。

学生端独立 SVG 和静态图包装文件（文件名以 `_svg.html` 结尾）支持点图放大，再点图缩小。交互内容要保留独立控件，不能导出为静态图包装文件。HTML 图示需要内部图形随嵌入视口缩放，保留 SVG 的 viewBox 与纵横比。

### 静态预览与原页

章节的「原文图示」按教材顺序展示，点击「展开完整图片」加载预览。生成器从原始 HTML 恢复内联 SVG 的标准大小写及命名空间，独立导出的 SVG 仍按 XML 严格检查。安全筛选通过的 SVG 及内嵌 PNG、JPEG 只作为图片加载，不拼接原始 HTML。单图上限 512 KiB，每章图片预览数据上限 8 MiB。脚本绘制、需要外部依赖、格式无法确认或超出上限的图请通过原页入口查看。

清单 `files[].media_counts` 覆盖全部源文件，`chapters[].media_audit` 统计去重后的章节。静态预览数量与需要回到原文查看的图示分别记录在 `static_previews` 和 `original_only`，画布和视频单独计数。导出风险针对提取目录中的版本，学生课堂已经单独修复的资源仍可能在旧导出目录中被标记。

## 2026-12-23 自动通过 + 例外队列（T10）

教材导入默认执行确定性检查（规则集 `import-review-v1`，实现见 `app/import_review.py`），不再要求教师逐题勾选，也不再把全部种子题写成教师已审：

- **自动通过**：`item_version.status=4, is_current=1`，`reviewed_by=NULL`，`provenance.review` 含规则集、通过的规则、checksum 与源文件 SHA-256；`review_note` 为 `auto-approved: import-review-v1 (...)`。
- **待审例外**：`status=3 (pending_review), is_current=0`，`provenance.review.exceptions` 列出失败规则与证据，进入教师例外队列。运行时选题仍只取 `is_current=1 AND status=4`，因此待审题不进入新题池；教师批准后（`status=4, is_current=1, reviewed_by=<admin>`，`provenance.review.decided_by=teacher`）才生效。
- **规则**：`missing_stem`、`missing_answer`、`invalid_answer_spec`、`unscorable_item`、`manual_drawing_grading`、`multi_subpart_without_rubric`、`wide_tolerance`、`missing_media_asset`、`seed_value_missing_from_source`、`extracted_spec_mismatch`；以及在 `data/rules/practice.json` 的 `review_flags` 中声明的规则（异常规则名取声明值，如 `intermediate_fields`）。单问短答无显式 rubric（如 Q2）与题干提到图但未绑定题图（如 Q6）只记 advisory，不阻断自动通过。
- **阈值**：`min_evidence`/`threshold` 按自动通过的可判分练习数计算；无自动通过练习的知识点暂为 `explanation_only`。
- **输出**：`python -m app.seed ch23 --db <db> --report <json>` 打印并写出自动通过/待审数与逐题规则；`app.import_review.report_for_db` / `pending_review_queue` 供教师端或后续任务读取。`app.course_import` 对未来章节复用同一评估器（章节仍为 draft，须单独发布）；AI 生成候选题仍不自动发布。

### ch23 结果（22 个版本）

| 结果 | 数量 | 题目 |
|---|---:|---|
| 自动通过 | 14 | 8 例题 + Q1、Q2、Q6、Q11、Q13、Q15 |
| 待审例外 | 8 | Q5（`unscorable_item` + `manual_drawing_grading`）；Q12/Q14/Q16（`multi_subpart_without_rubric`）；Q19（`wide_tolerance`）；Q20/Q22（`intermediate_fields`）；Q21（`intermediate_fields` + `wide_tolerance`） |
| 已退役 | 1 | Q5（`item.status=1`，版本待审、不 current） |

自动通过后的可选题量：heat 2 题（`min_evidence=2, threshold=0.75`）；filament/home/earth/fuse 各 1 题（`1, 2/3`）；grid/rcd/energy/water 暂无自动通过练习，为 `explanation_only`，待教师处理 Q19–Q22 例外后恢复。Q2（单问概念短答）与 Q6（题干提及 graph shape 但 `media=[]`）分别留有 `short_text_without_rubric` 与 `visual_reference_unbound` advisory。教师需在例外队列中逐条决定：Q5 是否继续退役/做文字改编、Q12/Q14/Q16 是否拆分 per-part rubric 或转 `multi_part`、Q19/Q20/Q21/Q22 的中间字段与容差口径、Q6 是否补题图关联。

重复导入按固定 `item_version.id` upsert，只更新内容与审核行，不触碰 `answer` / `kp_progress`，保留已作答历史与 Q5 退役状态；旧库启动时仅对缺少 `provenance.review` 的行补审核状态并重算阈值，不重建库。以上均为内容审核契约与数据状态，不含教师内容结论；人工验收框保持未勾选。

## 2026-12-23 教师工作台审核写回（T23）

- 教师工作台 `/teacher` 的「题目审核」默认只显示 `item_version.status=3` 的例外队列（ch23 为 Q5、Q12、Q14、Q16、Q19、Q20、Q21、Q22；计数与原因来自 `provenance.review`）。自动通过的 14 题不在默认队列，但可在「内容库」查看教师答案/评分点/解析步骤并对任意题发起复核。
- 审核动作：`通过`（`status=4, is_current=1`，`decision=teacher_approved`，备注可选）、`需修改`（`status=3, is_current=0`，`decision=teacher_changes_requested`，备注必填）、`转待审`（`status=3, is_current=0`，`decision=teacher_pending_review`，备注必填）。审核人记为 `AIT_REPORT_TEACHER_ID`（active 管理员）。
- `provenance.review` 保留原自动规则证据并追加教师决定（首次教师决定时保留 `auto_decision`）；每次动作在只追加的 `content_review` 表写一行历史（前后状态/决策、备注、reviewer、可选 `request_id`），可重审改判，最新行决定当前状态。`expected_status` / `expected_review_id` 乐观锁与 `request_id` 幂等防重复/并发覆盖（409 `review_conflict` / `idempotency_conflict`）。
- 写回是单事务：更新 `item_version` + 追加 `content_review` + 重算受影响知识点的 `assessment_mode/min_evidence/threshold`（仅统计 active、current、approved、gradeable=1 练习；与 T10 `kp_modes` 一致）。立即影响运行时新选题；不修改 `answer` / `kp_progress` / `lesson_session` / `event` / `turn_log`，历史作答、旧版本与已打开课次保持可追溯。已退役 Q5 即使版本通过仍不进入新题池。
- 旧库迁移通过 `ensure_review_schema` 增量 `CREATE TABLE IF NOT EXISTS` 完成，不升 `user_version`、不重建库。规则原因/用例见 `tests/test_teacher_workbench.py`；人工内容结论仍需教师填写，未自动批准任何例外题。

## 教材覆盖核对（T42）

物理导入的 `--report` JSON 和 `stage_course` 返回值均含内部 `coverage`。按教材路径、SHA-256 与目标核对例题和练习。`original` 取 HTML 题卡或同版本 V3 题源快照，`parsed` 只计已入库且来源版本一致的题。`pending_review` 和 `retired` 可重叠。`available` 表示题目符合投放条件，章节仍受发布开关限制。`answered` 按匹配版本去重计题，重试不重复计数。

只读复核用 `app.course_coverage.coverage_report(conn, inventory, student_id=...)`，省略学生时统计全部作答。物理清单用 `seed_inventory(parse_ch23(), 教材摘要)`，数学清单取 `read_course(...)["inventory"]`。原文定位见 `issues`，题目版本见 `item_versions`。小问按导入配置的稳定字段和小问标识核对，未结构化的多问文本沿用 T10 的审核提示。报告不写回审核状态，不触发出题。
