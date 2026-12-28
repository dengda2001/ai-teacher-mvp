# MAIC-09 复现命令（脱敏/本机）

以下命令只使用本机隔离目录和 localhost，不连接外部付费服务，不写现有用户数据。

```bash
# 1. MAIC-01 隔离 runtime（已准备过；若目录存在不要重复 prepare）
TASK=$(find .trellis/tasks -type d -name 12-28-maic-01-runtime -print -quit)
MAIC_ROOT=/tmp/maic01 bash "$TASK/research/runtime.sh" start
MAIC_ROOT=/tmp/maic01 bash "$TASK/research/runtime.sh" health

# 2. 生成脱敏双课 preview JSON
.venv/bin/python -m scripts.openmaic_preview --output /private/tmp/maic09.json

# 3. 运行 SDK/runtime 抽查（仅 localhost）
node scripts/openmaic_runtime.mjs

# 3b. 本批次隔离 BFF（避免占用既有 8100；仅 localhost）
.venv/bin/python -m scripts.openmaic_local serve --directory /private/tmp/maic-live09 --port 18109

# 4. 页面脚本；结果和截图落在 /private/tmp/maic09-results
node scripts/openmaic_browser.mjs
MAIC_COURSE=physics_heat MAIC_DEVICE=desktop node scripts/openmaic_browser.mjs
MAIC_DEVICE=mobile node scripts/openmaic_browser.mjs

# 5. 后端 rollout 验收
.venv/bin/python -m unittest -v tests.test_openmaic_rollout
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'

# 5b. 融合入口 fixture UI（拦截 HTTP；不是真实发布/跨域）
cd frontend && npm run dev -- --host 127.0.0.1
cd ..
MAIC_FRONTEND=http://127.0.0.1:5173 node scripts/openmaic_student_browser.mjs /private/tmp/maic09.json /private/tmp/maic09-student-results

# 6. 前端静态检查
cd frontend
npm run build
npm run lint
```

## MAIC-09 本批次复核（2026-12-29）

```bash
# 脱敏双课 fixture 入口：2 课程 × desktop/mobile = 4/4
MAIC_FRONTEND=http://127.0.0.1:5173 \
  node scripts/openmaic_student_browser.mjs \
  /private/tmp/maic09.json /private/tmp/maic09-student-results

# 真实 Runtime + 隔离 BFF + Vite 页面：2 课程 × desktop/mobile = 4/4
node scripts/openmaic_live_browser.mjs /private/tmp/maic-live09

# OpenMAIC 相关单测发现：45 项
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover \
  -s tests -p 'test_openmaic*.py'
```

本批次只使用 localhost、隔离临时目录和本地脱敏 fixture；不使用真实 provider/API key、不连接生产数据。

`runtime.sh stopped` 必须在本机检查后执行，确认 3091 端口释放且没有 runtime connection 文件。正式发布前另需记录 approved revision、cohort、观测窗口、停止条件和回退 revision；上述命令不执行灰度。
