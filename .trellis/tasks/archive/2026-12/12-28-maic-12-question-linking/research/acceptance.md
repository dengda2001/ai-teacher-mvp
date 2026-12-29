# MAIC-12 验收记录

验收日期：2026-12-29

## 结果

- `tests.test_openmaic_questions`：5/5 通过。
- OpenMAIC 全专项：`.venv/bin/python -m unittest discover -v -s tests -p 'test_openmaic*.py'`，67/67 通过。
- 真实 pilot 覆盖物理 `ch23_heating_effect_of_an_electric_current.html#heat`、数学 `Maths/3. length_area_volume.html#circles`，以及数学 workbook 题集。两课均经过 lesson review 后进入题集发布；题集中的模糊/需复核项使用教师 decisions 后才发布。

## 源文件与哈希

本轮验收使用仓库权威 HTML，未由 AI 改写题干、答案或解析。源文件 SHA-256：

| 课程 | 文件 | SHA-256 |
| --- | --- | --- |
| 物理 | `data/source/new-book/ch23_heating_effect_of_an_electric_current.html` | `eaf09806cfaf05ddffe40ac20adfd039865a684b7d9b7721399377322c18592f` |
| 数学 | `data/source/new-book/Maths/3. length_area_volume.html` | `1c25e4d55f3acecfa628a0f724c9d41fe430d6afae9dab771bad5b956ffca241` |

`Questions._record` 对题干、答案、解析保存原始 span 的 SHA-256；发布前会重新 draft 并比较整个 draft，任何 source drift 或 question drift 都拒绝发布。失败时保留上一份 approved/live revision。

## 教师复核与可选控件

- exact 关联可以进入发布，但所有 fuzzy、conflict、unlinked，以及带可选交互控件的记录都进入 `draft["review"]`，必须由教师提供 `resolutions`。
- workbook 题集不假定与教学 KP 同名：教师可把 workbook 题链接到 `circles` 或保留 `workbook`，决策随发布版本审计。
- 已识别的可选 3D/探索按钮（`workbookCone`、`tank`、`frustum`、`cylinderSphere`）不会被当成题目答案输入；记录在 `omitted_controls`，并将题目标为 review，提示教师确认其遗漏是有意的。
- 非 allowlist 的 `button/select/iframe/audio/video/input` 控件仍阻断 draft，报 `unsupported_question_control`，不得静默降级为纯文本。

## 正式提交边界与 MAIC-13 调用方式

MAIC-12 只负责教师审核后的共享题集、来源链接和证据。学生提交必须由 MAIC-13 的 assignment scope 先确认题目属于当前学生/课程分配，再调用：

```python
action = questions.formal_submit(
    revision=live_revision,
    path=question_path,
    payload=assignment_payload,
    snapshot=authoritative_snapshot,
    binding=assignment_binding,
    action_id=action_id,
)
```

调用要求 `revision` 是当前 teacher live revision，`questionVersionId` 与已发布题目 ID 及 `kpId` 链接一致，且 snapshot/binding 中的 lesson、prompt、gate、version 仍有效。返回值只是现有 LangGraph `/turn` 的 `submit` action（含 `expected_version` 和 `input`）；MAIC-12 不接受外部 `verdict`、`mastery` 或 `unlocks_gate` 作为权威，也不直接判题、写 mastery、重试或解锁 gate。MAIC-13 不得把学生数据写回共享题集；应携 assignment/tenant/student binding 调用现有 `/turn`，由 LangGraph 产生 verdict、证据、mastery 与后续路由。

本任务不启动、不实现 MAIC-13；以上仅是 MAIC-13 的受限调用契约。
