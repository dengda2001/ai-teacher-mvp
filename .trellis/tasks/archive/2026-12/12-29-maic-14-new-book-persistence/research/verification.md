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
- 共同路径：48；按 manifest/report 与 review.sqlite 的 `path → sha256` 对照，48/48 一致
- 仅 New Book：`didnt check/Maths/1. real_numbers.html`
- 仅 review：无

### sha256 复核命令与结论（MAIC15 启动复核）

复核命令（按字节读取源 HTML，避免文本解码口径差异）：

```text
python3 -c 'import sqlite3,json,hashlib,pathlib; a={i["path"]:i["sha256"] for i in json.load(open("data/openmaic.local/manifest-2.json"))["files"]}; b=dict(sqlite3.connect("file:data/bank-review-media-v4/review.sqlite?mode=ro",uri=True).execute("select path,sha256 from chapter")); print(len(a),len(b),sum(a.get(k)==v for k,v in b.items()),sum(hashlib.sha256((pathlib.Path("data/source/new-book")/k).read_bytes()).hexdigest()==v for k,v in a.items()))'
```

输出：`49 48 48 49`。结论是 review.sqlite 覆盖 New Book 的 48 个共同路径且全部哈希一致；唯一缺失路径为 `didnt check/Maths/1. real_numbers.html`，不是内容哈希差异。以上差集仅作为只读证据，不触发同步、覆盖或批准。

## 安全与限制

- `data/openmaic.local` 权限为 `700`；`*.local` 忽略规则命中。
- Git 工作树中仅有本轮任务规划/证据新增；既有 `data/ch23_legacy.sqlite` 与 `.idea/` 用户改动未触碰。
- 未执行 provider、课程生成发布、教师审核、学生分配或生产操作；三课试制留给 MAIC15。
