# 跨学科全章模拟设计

入口　app/eval.py、evals/cases、tests/test_full_chapter_sqlite.py

复用 T19 情境与评测入口。按当前可用动作和题型驱动，分离路由替身、真实离线判分与可选模型抽检。

T46 轨迹记录只用隔离测试数据，逐步核验等待动作、终止原因与证据增量，失败保留可复现输入。
