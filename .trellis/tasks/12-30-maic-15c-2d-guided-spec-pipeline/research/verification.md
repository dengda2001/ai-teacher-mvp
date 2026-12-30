# MAIC-15C-2D 验证记录

日期：2026-12-30。范围：guided-board spec 候选生成 + 教师审核版本库（通用，不针对单一课程）。

## 实现

- `prompts/openmaic/guided_board/system.md`：从任意 KP 的 teacher_script + source_quotes 生成 `openmaic-guided-board/1` spec 的规则（分片公式、逐项 reveal/focus、思考题不泄答案、来源引用、单教师口吻、无 theme/animation）。
- `app/openmaic_guided_spec.py`：
  - `build_context(course, target)`：任意 preview course 的 teacher_script + intro 文本 + source_quotes；
  - `validate_candidate(spec, context)`：guided schema + kp_id 匹配 + lines 3-12/parts 4-60/steps 5-30 + 至少 speech/reveal + 带 `?` 的 speech + style=question 行 + source_refs ⊆ 提供 selector + 文本 part 无标记 + question 禁止 answer/correct 字段；
  - `generate(course, target, out_dir)`：deepseek-flash、深度思考关、缓存指纹、逐次 ledger、预算 0.50 CNY、最多 2 次带校验错误反馈重试；
  - `GuidedBoardStore`（SQLite）：append-only revision（revision=sha256(kp_key, spec)）、checksum 防篡改、submit/approve/latest_approved、批准旧 revision 即回滚。
- `scripts/openmaic_guided_spec.py`：CLI `generate/validate/submit/approve/latest`，可对任意 `--course/--target` 使用。
- `app/openmaic_guided_board.py`：question 字段收窄为 `{prompt, options?}`，拒绝 answer/correct 等扩展键。
- `tests/test_openmaic_guided_spec.py`：5 项测试（上下文、校验拒绝项、缓存/重试/预算/配置、store/回滚/篡改、CLI）。

## 真实生成验证（非 heat，验证通用性）

```text
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.openmaic_guided_spec generate --target filament
```

- 结果：`status=generated`，usage `[2397, 1481]`；候选保存到 `data/openmaic.local/maic15-guided-specs/physics_heat.filament.candidate.json`（未自动批准；需教师审核）。
- 候选内容（filament）：6 行/9 步，含 `V = I R`、`R = V / I` 分片、ohmic/non-ohmic 说明、思考题三选项（未标正确答案）、source_refs 4 条来自 teacher_script source_refs；`validate` 输出 `ok`。
- 未修改现有 heat spec/组件；教师审核通过后可用 `submit/approve/latest` 写入版本库并由预览构建使用。

## 测试

- `tests.test_openmaic_guided_spec` 5 项通过；OpenMAIC 专项 125 项通过；全量 670 项通过。
