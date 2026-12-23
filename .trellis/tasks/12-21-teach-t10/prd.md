# T10 题目与讲义导入契约

P0 · 前置任务 [T09](../archive/2026-12/12-21-teach-t09/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

app/seed.py、docs/contracts.md、tests/test_seed_sqlite.py。拆出内容包校验，保留来源定位、图表、题型、答案、评分点与审核状态。

## 验收

- [ ] ch23 对齐 9 个可教点、8 例题、14 道原练习，逐题核对小问和评分能力，缺答案、漏评或无法渲染的题进入待审。重复导入不覆盖历史作答。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-21 verification

Review-only import complete for 48 chapters. 1,276 records with source and review flags. Q06/13/21 scoring gaps tracked in T29. Manual per-part review still open. See [review snapshot](../../../docs/question-bank.md). Backend suite passed 353 tests. Offline eval passed.

## 2026-12-22 review snapshot

Rebuilt V2 from 48 chapters, 1,276 practice candidates and 452 examples. Added separate location and proposed skill links, visual provenance and review queues. 244 exercises still need specific skill assignments. See [V2 contract](../../../docs/question-bank.md).

## 2026-12-22 V3 verification

V3 has 141 rule-assisted and 84 agent-assisted classification proposals out of 244 unresolved exercises. 19 remain unassigned. 284 proposed criteria across 157 exercises are linked to source evidence, pending teacher review. See [V3 report](../../../docs/question-bank.md). 383 backend tests and 33 offline evaluations passed.

## 2026-12-23 自动通过 + 例外队列

- **实现**：新增 `app/import_review.py`（规则集 `import-review-v1`、checksum/证据、队列报告/查询）；`app/seed.py` 改为确定性自动通过 + 待审例外，仅按自动通过/教师批准的可判分练习重算阈值，保留相同 checksum 的教师决定，支持 `--report` 与 CLI 队列摘要；新增 `migrate_legacy_review` 并在 `api/service.py` 启动时对旧种子行做非破坏迁移；`app/course_import.py` 复用同一评估器；`data/rules/practice.json` 为 Q20–22 声明 `intermediate_fields`；`infra/item_rules.py` 兼容新旧 `review_note`；更新 `docs/contracts.md`、`docs/question-bank.md`。
- **复现条件**：临时 SQLite，不触碰 `data/ch23_legacy.sqlite`、`.idea/` 与其他任务；`.venv/bin/python -m app.seed ch23 --db /tmp/t10_seed_test.sqlite --report /tmp/t10_report.json`。
- **结果**：
  - 22 个 item_version：自动通过 14（8 例题 + Q1/Q2/Q6/Q11/Q13/Q15，`status=4,is_current=1,reviewed_by=NULL`，`provenance.review` 含规则、checksum、源 SHA-256）；待审 8（Q5、Q12、Q14、Q16、Q19、Q20、Q21、Q22，`status=3,is_current=0`，进入例外队列）；已退役 Q5 保持 `item.status=1`。
  - 阈值：heat 2/0.75；filament、home、earth、fuse 各 1/(2/3)；grid、rcd、energy、water（暂无自动通过练习）为 explanation_only；待教师批准 Q19–Q22 后恢复。
  - 重复导入回归：已有 `answer`、`kp_progress`、原 `item_version.id` 与 Q5 退役状态均保留；历史作答到待审版本也不丢失。旧库模拟迁移（22 行、幂等）与 `data/ch23.sqlite` 临时副本迁移均保留数据并得到相同 14/8 结果。
  - 单测：`.venv/bin/python -m unittest discover -s tests` → 476 tests OK；`tests/test_course_import.py` 通过（Financial Maths 20 个可用版本自动通过）。
  - 离线 eval：`.venv/bin/python -m app.eval` → total=33 passed=33 failed=0 assertions=418。
- **未验证/未决**：
  - 未勾选上方仍开放的 ch23 人工验收框；Q12/Q14/Q16 的分问 rubric、Q20–Q22 的中间字段与容差口径、Q19 容差、Q5 继续退役或文字改编、Q6 题图绑定仍需教师决定（已作为待审/ advisory 记录，未作内容结论）。
  - 未做浏览器/手机渲染复核、未用真实 LLM judge 校准 Q12/Q14/Q16；未触碰 `data/ch23_legacy.sqlite`，其真实历史数据迁移需另行在副本上验证。
