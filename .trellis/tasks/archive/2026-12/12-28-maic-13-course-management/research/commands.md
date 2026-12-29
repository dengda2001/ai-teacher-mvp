# MAIC13 验收命令与边界

## 隔离配置

验收使用 `/private/tmp/maic13-live` 作为临时目录，包含仅用于演练的 `courses.json`、SQLite 数据库、`preview.json`、`runtime.json` 以及运行截图。原生 OpenMAIC runtime 使用 `127.0.0.1:3091`；学生端 Vite 使用现有 `127.0.0.1:5173`。本目录和服务均不代表生产配置。

```bash
.venv/bin/python -m scripts.openmaic_local prepare --directory /private/tmp/maic13-live
.venv/bin/python -m scripts.openmaic_local assignments --directory /private/tmp/maic13-live
bash scripts/openmaic_bridge_runtime.sh start
node scripts/openmaic_runtime.mjs /private/tmp/maic13-live/preview.json /private/tmp/maic13-live
MAIC_NATIVE=1 node scripts/openmaic_assignment_browser.mjs /private/tmp/maic13-live
```

课程映射只读地指向已生成的 runtime rehearsal；没有向生产学生、生产课程或生产数据库写入映射。真实新课程必须先完成内容审核/发布，且必须具备 MAIC-09 的外部课堂证据后才能接入。

## 验收结果（2026-12-29）

- `.venv/bin/python -m unittest discover -v`: 616/616 通过。
- `.venv/bin/python -m unittest -v tests.test_openmaic_rollout tests.test_openmaic_courses`: 10/10 通过。
- `frontend/./node_modules/.bin/tsc -p frontend/tsconfig.app.json --noEmit`: 通过。
- `frontend/npm run build`: 通过。
- `frontend/npm run lint`: 退出码 0；保留项目已有 lint warning，未作为错误。
- `MAIC_NATIVE=1 node scripts/openmaic_assignment_browser.mjs /private/tmp/maic13-live`: 通过，输出 `Teacher assignment, student classroom mapping and revocation OK`。覆盖教师分配、学生课程读取、物理/数学课堂映射、撤销后学生端清空，并执行旧页 `/api/lessons` 403 断言。

## 脱敏证据

- `/private/tmp/maic13-live/student-assigned.png`：学生端显示两门已分配课程。
- `/private/tmp/maic13-live/student-physics_heat.png`、`student-maths_circles.png`：课程入口与课堂页。
- `/private/tmp/maic13-live/student-native-physics_heat.png`、`student-native-maths_circles.png`：原生课堂入口。
- `/private/tmp/maic13-live/student-revoked.png`：撤销后的学生端状态。

截图只含演示学生、演示课程和临时数据；不能作为生产发布证明。MAIC-09 课堂能力仍以其独立归档任务和外部证据为准。
