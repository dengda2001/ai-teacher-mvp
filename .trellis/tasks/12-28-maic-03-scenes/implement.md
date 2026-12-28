# 执行计划：场景生成与按段播放

1. [ ] 读取 maic-02 契约、T43 固定版本和原版模板；锁定 `de331b9` 与 5s/原生 widget 规则。
2. [ ] 定义 `KPInput`、`SegmentPlan`、错误码、版本和幂等键；补充物理/数学 fixture，禁止 Demo ID。
3. [ ] 实现预检：来源、目标、变量、约束、关系、预测/操作/反馈覆盖；输出可审核报告。
4. [ ] 接入 OpenMAIC 原生 generation/DSL/renderer，生成 slide 与 interactive；校验四类 widget action 及 reveal 顺序。
5. [ ] 实现 segment 播放适配：动作先于讲解、短 laser、spotlight/换页/暂停恢复/5s 清除；不改变原版默认路径。
6. [ ] 运行 schema、目标存在性、关系可验证性、幂等、双课生成和导出回归；失败时保留证据并回退。
7. [ ] 交给 maic-09 做页面与两真实课程验收；未通过桌面/移动/触摸/恢复项不得发布。

## 停止与回退

发现版本漂移、密钥缺失、来源不完整、目标缺失、widget 非法、关系不可验证或恢复断点不一致时立即停止该 segment；保留上一 `validated` 版本和日志，撤销候选发布，不修改旧 Demo 或课堂数据。

## 验证命令（实现后）

- `python3 -m pytest ...`（契约/生成/播放单测）
- `node ...`（OpenMAIC schema、双课 fixture、导出与幂等检查）
- 页面截图和真实触摸由 Luna 按 maic-09 记录；本任务不以未执行的页面检查宣称通过。
