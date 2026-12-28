# MAIC-10 New Book 验收报告（脱敏）

日期：2026-12-29。本报告只记录本机离线扫描结果，不包含教师题解、学生数据、密钥或生产 URL。

## 最终 VERSION=3 结果

命令：

```bash
.venv/bin/python -m app.openmaic_new_book \
  --db /tmp/maic10final.sqlite --report /tmp/maic10final-1.json
.venv/bin/python -m app.openmaic_new_book \
  --db /tmp/maic10final.sqlite --report /tmp/maic10final-2.json
.venv/bin/python -m unittest -v tests.test_openmaic_new_book
```

首轮：49/49 文件，`hits=0`、`misses=49`、`blocked=0`、`preview_only=19`。

二轮：49/49 文件，`hits=49`、`misses=0`、`blocked=0`、`preview_only=19`。

内容计数（两轮一致）：KP 613；image 929；formula 10277；experiment 31；example 555；practice 1320；solution 1735。专项测试 11/11 通过，覆盖来源锚点、增量缓存、不可变 revision、失败阻断、动态新增/删除来源、独立答案和教师备注范围。

## 来源清单

完整 49 文件相对路径见 `manifest-redacted.txt`。其中 `didnt check/` 下 19 个文件明确保持 baseline-preview-only，不自动发布；其余 30 个文件为当前权威输入。报告保留每个 extracted item 的 source path、anchor 和 source fingerprint，但本摘要不展开内容文本。

## 口径限制

- 这是离线解析与发布保护验收，不是生产发布或人工审核结论。
- New Book HTML 是权威输入；未声明教材事实正确性，也未公开任何教师题解。
- 未执行真实 provider、生产多 worker、跨域认证、灰度观测或生产回退。
- preview-only 来源不可自动 publish；任何缺失来源、重复 ID、引用断裂或顺序/计数漂移应阻断并保留旧 approved revision。
