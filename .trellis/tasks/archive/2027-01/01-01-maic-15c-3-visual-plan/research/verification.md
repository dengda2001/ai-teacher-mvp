# MAIC-15C-3 验收记录

2027-01-01

- 真实生成命令：`.venv/bin/python -m scripts.openmaic_visual_plan generate --source data/openmaic.local/maic15-script/preview.json --course physics_heat --target heat --language zh --out /private/tmp/maic15c3`。
- 首次调用因 `speech_count` 触发 `fallback`/`blocked`；按同参数重试后生成候选，输出 `candidate.json`，预算峰值为 `0.013102` CNY。
- 再次运行同命令返回 `cached: true`，`usage` 与预算保持不变，证明缓存命中未重复计费。
- `validate` 加 `--spec /private/tmp/maic15c3/candidate.json` 返回 `ok`。
- `.venv/bin/python -m unittest -v tests.test_openmaic_visual_plan tests.test_openmaic_guided_spec`：9/9 通过。
- 当前仅证明候选生成、校验、缓存与降级边界；语义误标、动作重叠、跨学科盲测及教师审核仍待人工/MAIC-15C-7，未标注教师已审批，也未接入生产发布。
