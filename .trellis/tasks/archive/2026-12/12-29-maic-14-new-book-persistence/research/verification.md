# MAIC14 验收记录（脱敏）

日期：2026-12-29。仅记录离线本地统计与哈希集合对照；报告原文和 SQLite 均保留在被 `.gitignore` 忽略的 `data/openmaic.local/`，不纳入提交。

## 两轮持久化

命令（两轮复用同一私有数据库）：

```text
.venv/bin/python -m app.openmaic_new_book --db data/openmaic.local/new-book.sqlite --report data/openmaic.local/manifest-1.json
.venv/bin/python -m app.openmaic_new_book --db data/openmaic.local/new-book.sqlite --report data/openmaic.local/manifest-2.json
```

| 轮次 | 文件总数 | hits | misses | blocked | preview_only | KP | image | formula | experiment | example | practice | solution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 49 | 0 | 49 | 0 | 19 | 613 | 929 | 10277 | 31 | 555 | 1320 | 1735 |
| 2 | 49 | 49 | 0 | 0 | 19 | 613 | 929 | 10277 | 31 | 555 | 1320 | 1735 |

contract=`source-units-v1:new-book-v1`，version=`3`。未调用 `approve` 或 `publish`。

## review.sqlite 只读路径/sha256 对照

读取 `data/bank-review-media-v4/review.sqlite` 的 `chapter(path, sha256)`，未执行写操作；New Book 侧为 49 个 manifest 文件，review 侧为 48 个 chapter 路径。

- 仅 New Book：`didnt check/Maths/1. real_numbers.html`
- 仅 review：无
- 共同路径：48；sha256 相同 39；sha256 不同 9
- 不同哈希路径：`Maths/3. length_area_volume.html`、`ch18_static_electricity.html`、`ch19_potential_difference.html`、`ch23_heating_effect_of_an_electric_current.html`、`didnt check/Maths/10. probability_and_statistics.html`、`didnt check/Maths/12. trigonometry.html`、`didnt check/Maths/13. coordinate_geometry_line.html`、`didnt check/Maths/17. proof_by_induction.html`、`didnt check/Maths/9. integral_calculus.html`

以上差集仅作为只读证据，不触发同步、覆盖或批准；哈希值未在本记录展开，避免报告膨胀，原始报告仍只在本地忽略目录。

## 安全与限制

- `data/openmaic.local` 权限为 `700`；`*.local` 忽略规则命中。
- Git 工作树中仅有本轮任务规划/证据新增；既有 `data/ch23_legacy.sqlite` 与 `.idea/` 用户改动未触碰。
- 未执行 provider、课程生成发布、教师审核、学生分配或生产操作；三课试制留给 MAIC15。
