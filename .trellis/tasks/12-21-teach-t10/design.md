# T10 design · 自动通过 + 例外队列

## 决策

教材导入默认走确定性自动检查；通过者记为自动通过（approved），不通过或需教师判断者进入待审队列（pending_review），不再由种子把所有题写成教师已审。

### 状态表示（不重建库、不改历史作答）

| 结果 | `item_version.status` | `is_current` | `reviewed_by` | `review_note` | `provenance.review` |
|---|---:|---:|---|---|---|
| 自动通过 | 4 approved | 1 | NULL | `auto-approved: import-review-v1 (...)` | `decision=auto_approved`, `decided_by=auto_rules`, checks/exceptions/checksum/source_sha256 |
| 待教师复核（例外） | 3 pending_review | 0 | NULL | `pending review: import-review-v1 (规则...)` | `decision=pending_review`, 失败规则与证据 |
| 教师通过/驳回（后续） | 4/5 | 1/0 | admin id | 教师备注 | `decided_by=teacher`；相同 checksum 的再次 seed 保留教师决定 |

- 满足 `CHECK (is_current = 0 OR status = 4)`：pending 版本不 current，运行时 `approved_for_kp` / `approved_for_chapter` 的 `is_current=1 AND status=4` 天然排除，无需改选题 SQL。
- 现有 `item_version.id`、`answer.item_version_id`、`kp_progress` 均不变；重跑 seed 只按主键 upsert 内容/审核行，不写学习表。
- `item.status` 仅表示整体下架：Q5 仍为 1；待审普通题为 0 但无 approved current 版本，不可被选。
- 旧库不重建：`ensure_schema` 不升 `user_version`；新增 `migrate_legacy_review` 只对缺少 `provenance.review` 的 ch23 旧种子行补审核状态并重算阈值，启动时与 `retire_legacy_drawing` 一起执行；手工重跑 `seed_ch23` 同样安全。

### 阈值与可见性

阈值按“自动通过的可判分练习数”计算：`n=min(3, approved_gradeable_practice)`；`n=0` → `explanation_only`。待审题不进入新题池，后续教师批准后重跑/迁移才计入。

### 自动检查规则（`app.import_review`，规则集 `import-review-v1`）

- `missing_stem` / `missing_answer`：题干或参考答案为空。
- `answer_spec_scorable`：`answer_spec` 可解析；numeric 字段有 key/数值/非负容差；mixed 的 written 有 key+rubric；`multi_part` 通过 `domain.multipart.parse_spec`。
- `scorable_item`：`gradeable=0` 进入待审（Q5）。
- `manual_drawing_grading`：练习含 draw/sketch/plot/construct，文字不能自动判分（Q5）。
- `multi_subpart_without_rubric`：练习为无分问 rubric 的 `short_text`，但题干含 ≥2 个任务句或分问标记（Q12/Q14/Q16）。
- `tolerance_band`：绝对容差 ≥1 且相对容差 >2%（Q19/Q21）。
- `declared_review_flags`：`data/rules/practice.json` 声明的教师判断项（Q20–22 `intermediate_fields`）。
- `media_references`：媒体引用缺路径/ID 或文件不存在/不可解析。
- `source_answer_values`：参考解数值须能在教材参考答案原文中定位（规范化数字后匹配）。
- `extracted_spec_match`：可选比对提取器规格；种子值已由参考答案验证时降为 advisory（V3 提取差异不覆盖种子）。
- 非阻断 advisory：`short_text_without_rubric`（单问短答，如 Q2）、`visual_reference_unbound`（如 Q6 题干提 graph 但未绑定题图）、`extracted_spec_mismatch`。

### ch23 预期结果

- 自动通过 14：8 例题 + Q1/Q2/Q6/Q11/Q13/Q15。
- 待审 8：Q5（unscorable_item, manual_drawing_grading）、Q12/Q14/Q16（multi_subpart_without_rubric）、Q19（wide_tolerance）、Q20/Q22（intermediate_fields）、Q21（intermediate_fields + wide_tolerance）。
- 阈值：heat 2/0.75、filament 1/(2/3) 不变；home/earth/fuse 变 1/(2/3)；energy/water 暂为 explanation_only，待教师批准例外后恢复。
- 例外队列输出：DB 中 `status=3` + `provenance.review`；`app.import_review` 报告函数；`python -m app.seed ch23 --report <json>` 与 CLI 摘要。
- 未来章节导入（`app/course_import.py`）复用同一评估器写入审核状态与报告；AI 生成题（`bank_draft`）仍不自动发布。
