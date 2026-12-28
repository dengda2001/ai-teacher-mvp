# MAIC-01 Runtime 基线复现记录

> 本文记录固定出处、可复现命令、隔离边界和已回报证据；不把页面展示当作教学证据。运行过程不要求保留本机临时目录，服务停止后也不删除课程库。

## 固定出处与归档路径

- 上游固定版本：OpenMAIC `de331b9dcccf62d51475637292b091ef61f2c6c3`。
- 上游固定出处：[OpenMAIC commit de331b9](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3)。GitHub 按 commit 重新打包时归档元数据可能不同，不能只凭重新下载包的 SHA 认定一致；必须同时核对 commit、PAX comment 和本记录的归档 SHA。
- 原始归档：`/tmp/openmaic-source27.tar.gz`。
- 归档校验：`sha256=f086c290373459c0049f0b4da07d1b5ea462ef78a8d5b8345afd9cfad1e609e4`。
- 解包后的独立 Runtime 根目录：`/tmp/maic01`；`runtime.sh` 默认将归档解到该目录并使用 `--strip-components 1`。
- 归档出处可由以下命令核验；压缩包前 1024 字节的字符串尾部包含 PAX comment：

  ```bash
  shasum -a 256 /tmp/openmaic-source27.tar.gz
  gzip -dc /tmp/openmaic-source27.tar.gz | head -c 1024 | strings
  # 尾部应见：PAX comment=de331b9dcccf62d51475637292b091ef61f2c6c3
  ```

- 任务内复现脚本：[`runtime.sh`](runtime.sh)；SDK 检查脚本：[`sdk.mjs`](sdk.mjs)。脚本只使用 `/tmp` staging，不把上游源码复制进仓库。

## 冷安装与复现路径

前提是已安装 Node/npm，且没有全局 `pnpm` 依赖。冷安装必须在服务启动前完成，并确认安装命令退出码为 `0`。任务目录用动态查找，避免归档或复制任务后写死路径：

```bash
cd /Users/dd/projects/ai-teacher-mvp
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
MAIC_ROOT=/tmp/maic01 MAIC_ARCHIVE=/tmp/openmaic-source27.tar.gz \
  bash "$TASK/research/runtime.sh" prepare
```

`prepare` 内实际执行的包管理命令是：

```bash
npx --yes pnpm@10.28.0 install --frozen-lockfile
```

也就是说，`npx` 负责临时取得指定版本的 pnpm；不应改用未固定版本的全局 `pnpm`。安装日志写入 `/tmp/maic01/install.log`。首次启动失败的已知原因是安装仍停在 `postinstall` 阶段；必须等待安装进程真正结束并确认 exit `0` 后，才能执行 `start`，不能并行启动或根据部分日志判断安装完成。

## 单账号、无密钥与服务边界

`runtime.sh start` 的启动环境使用 `env -i`，仅注入运行所需的 `PATH`、隔离 `HOME`、单账号标志和端口相关设置：

```bash
cd /tmp/maic01
env -i PATH="$PATH" HOME="$PWD" OWNER_SINGLE_USER=true \
  OWNER_SINGLE_USER_ID=teacher01 NEXT_TELEMETRY_DISABLED=1 \
  node launcher/next.mjs dev --port 3091
```

- 该基线是单教师、单 owner 身份：`teacher01`；不是多租户或生产认证验收。
- `start` 会拒绝已存在的 `.env`、`.env.local`、`.env.development`、`.env.development.local`，避免把密钥带入基线。
- 不在仓库、命令、日志或本文记录任何 API key；本基线不以密钥值作为复现材料。
- 端口固定为 `3091`；启动前必须确认端口未被占用，避免重复进程。
- 停止后用 `runtime.sh stopped` 检查端口已释放且没有生成 `data/runtime/connection.json`；失败时保留日志和隔离目录，不清理旧双课任务。

## 复现顺序与 SDK 检查

```bash
# 终端 A：仅在 prepare 已 exit 0 后启动
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
MAIC_ROOT=/tmp/maic01 bash "$TASK/research/runtime.sh" start

# 终端 B：健康检查
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
MAIC_ROOT=/tmp/maic01 bash "$TASK/research/runtime.sh" health

# 终端 B：SDK/导入、导出、恢复和能力边界检查
MAIC_ROOT=/tmp/maic01 node "$TASK/research/sdk.mjs"
```

健康检查应确认 contract `0.35.0`、principal owner `teacher01`、principal kind `user`。`sdk.mjs` 使用任务已有 `.trellis/.runtime/openmaic-dual-pilot/maths.maic.zip` 做隔离导入，检查课程场景、导出/恢复和 speech 能力；`copyCourse` 的预期结果是 `NOT_IMPLEMENTED`，只能记录为当前版本限制，不能变成后续硬依赖。

若首次导入中断，可在同一隔离目录按脚本支持的 `resume <course-id>` 继续；不要重复注册同一逻辑操作或启动第二个服务。完成后先停止服务，再执行：

```bash
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
MAIC_ROOT=/tmp/maic01 bash "$TASK/research/runtime.sh" stopped
```

## 已回报的运行证据

- 冷安装已完成，耗时 `2m12.7s`；服务端口 `3091`。
- capabilities 返回：`user` service，owner `teacher01`，runtime `1.7.0`，contract `0.35.0`。
- 在空课程库中导入数学包后，snapshot 为 `seq=4`，三个场景 action 数为 `[15, 8, 8]`。
- `copyCourse` 返回 HTTP `501` / `NOT_IMPLEMENTED`；仍按当前版本限制处理，不作为依赖。
- 导出大小为 `131100` bytes；恢复后的课程与原课程脚本摘要一致。完整恢复摘要曾写入 `/tmp/maic01/baseline.json`，仅作当次临时证据，不是其他机器复现的依赖。
- speech 检查返回 HTTP `400` / `MISSING_PROVIDER`；这表示当前无 provider 配置，不能据此宣称语音能力可用。
- 页面事实已回报：课堂播放成功；输入打断可暂停、取消并恢复；白板可打开/关闭；数学角度 `60→61` 后交互更新；回到首场景后再次播放成功；问答提交空内容只显示 notice，表示已提交，不认作有效回答。
- 页面截图证据归档为 [`evidence/entry.png`](evidence/entry.png)、[`evidence/interactive.png`](evidence/interactive.png)、[`evidence/whiteboard.png`](evidence/whiteboard.png)、[`evidence/question.png`](evidence/question.png)。

## 验证结果

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 归档 sha256 与 PAX comment | 已核对 | `f086c290373459c0049f0b4da07d1b5ea462ef78a8d5b8345afd9cfad1e609e4`；PAX `de331b9dcccf62d51475637292b091ef61f2c6c3` |
| 冷安装 exit 0（含 postinstall 完成） | 已回报，耗时 `2m12.7s` | 临时安装日志（未入库） |
| 单账号健康检查 | 已回报 | `3091`，`teacher01`，runtime `1.7.0`，contract `0.35.0` |
| 原版课程导入/场景读取 | 已回报 | 空库导入数学包；snapshot `seq=4`，`[15,8,8]` |
| `copyCourse` 返回 `NOT_IMPLEMENTED` | 已回报 | HTTP `501` / `NOT_IMPLEMENTED` |
| 导出后恢复与内容摘要一致 | 已回报 | `/tmp/maic01/baseline.json`（临时证据） |
| speech provider | 已回报为未配置 | HTTP `400` / `MISSING_PROVIDER` |
| 页面播放/打断/白板/角度交互/回首场景/提问 UI 提交 | 已回报 | [`evidence/entry.png`](evidence/entry.png)、[`evidence/interactive.png`](evidence/interactive.png)、[`evidence/whiteboard.png`](evidence/whiteboard.png)、[`evidence/question.png`](evidence/question.png)；question 仅显示“思考中”，没有模型答案 |
| 服务重启 | 已核对 | 首次停止后重启，health HTTP 200；`sdk.mjs verify` 两个 snapshot 均 `seq=4`、`[15,8,8]`、摘要一致；二次正常停止 |
| 停止后端口释放与 connection 文件检查 | 已核对 | `runtime.sh stopped` 成功 |
