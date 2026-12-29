# MAIC14 设计

数据流：`NewBook.MANIFEST + current HTML → local SQLite revisions/cache → redacted report`；独立对照流为 `review.sqlite read-only → path/sha256 set comparison → redacted evidence`。

数据库只作为本地试制缓存，禁止写入 `review.sqlite`。两轮复用同一 local DB：第一轮建立快照，第二轮验证 source/parser fingerprint 的缓存命中；preview-only 文件保持不可发布。报告原文留在 `*.local`，研究文件只保留摘要统计和哈希差集。

后续子任务边界：MAIC15 只生成三门试制输入/结果；MAIC16 只负责教师左右对照和局部重生成；MAIC17 只负责审核、发布、课程分配闸门；MAIC18 只负责真实语音联调与回退。各自不得绕过教师审核或把 OpenMAIC 播放状态当教学真相。
