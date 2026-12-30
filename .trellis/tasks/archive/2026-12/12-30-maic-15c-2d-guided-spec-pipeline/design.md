# MAIC-15C-2D 技术设计

## 输入上下文

`build_context(course, target)` 从 preview.json 的 `courses[0]`（任意 course_id）读取：
- `teacher_script[target]`：`question`、`understand`、`takeaway`、`speech_units[]`、`source_refs[]`（selector+quote）；
- intro plan（`kp_id=target, role=intro`）：`title`、body 元素纯文本；
- 输出 `{course:{title,language}, kp:{target,title,intro_line,question,understand,takeaway}, teacher_script:[{scene,text}], source_quotes:[{selector,text}]}`。

`source_quotes` 作为唯一事实依据；缺失 teacher_script 报 `teacher_script_missing`。

## 生成与校验

- 模型/尺寸/重试：`MODEL=deepseek-flash`、`MAX_TOKENS=3000`、`ATTEMPTS=3`、`LIMIT=0.50 CNY`；复用 teacher_script 的 `estimate()`/缓存放 `cache/`、attempts ledger 放 `attempts/`。
- 输出校验 `validate_candidate(spec, target, selectors)`：`openmaic_guided_board.validate_spec(spec)`；`spec.kp_id == target`；`3 <= len(lines) <= 12`；`4 <= parts <= 60`；`5 <= len(steps) <= 30`；至少有 speech 和 reveal；至少一句带 `?` 的 speech；`source_refs` 必须是提供 selector 的子集且非空（有引文时）；question 字段只允许 `prompt/options`（`openmaic_guided_board.validate_spec` 已限制，无 answer/correct 字段）。
- 失败时把 issues 作为 user feedback 追加（assistant 原始 JSON + 校验错误），最多 ATTEMPTS；仍失败返回 `{status:"fallback", errors:[...]}`。

## 版本库

SQLite 表：
- `guided_specs(revision TEXT PRIMARY KEY, kp_key TEXT, spec TEXT, checksum TEXT, created_at INTEGER)`；`revision = sha256([kp_key, spec_json])`，checksum = sha256([kp_key, revision, spec_json])，append-only；
- `guided_spec_approvals(revision TEXT, reviewer TEXT, created_at INTEGER)` 记录批准，latest_approved 取 approvals 表 id 最大且 kp_key 匹配的 revision；approve 任意已知 revision 追加审批记录即生效（批准旧 revision 即回滚）；读时校验 spec/checksum，篡改返回 ValueError。

## CLI

`python -m scripts.openmaic_guided_spec generate --source ... --course ... --target ... --out ...`
`validate --spec ...`；`submit --db ... --key ... --spec ...`；`approve --db ... --revision ... --reviewer ...`；`latest --db ... --key ...`。
