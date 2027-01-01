# MAIC-15C-6 验收准备记录

2027-01-01

- 已恢复隔离的上一版预览服务：`.venv/bin/python -m scripts.openmaic_local serve --directory /private/tmp/maic31-revised --port 18109`，当前由 PID 34061 监听 `127.0.0.1:18109`。
- 同时保留既有 `5173`（PID 3592）与 `3101`（PID 17469）服务，未停止或修改任何进程。
- 双科路径与讲稿—视觉时序边界待后续验收：需分别核对 physics/maths 的来源版本、speech_index 对齐、暂停/恢复/重播及缺失视觉资源回退；本记录不宣称宿主同步或教师审核通过。
