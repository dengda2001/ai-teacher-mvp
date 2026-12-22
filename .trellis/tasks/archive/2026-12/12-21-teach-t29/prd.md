# T29 混合题漏评保护

P1 · 前置任务 [T02](../12-21-teach-t02/prd.md)、[T10](../../../12-21-teach-t10/prd.md) · [任务表与公共验收](../../../../../docs/teaching-backlog.md) · [设计](../../../12-21-teaching-quality/design.md)

## 目标与入口

app/seed.py、view、Dock、tests/test_grade.py。拆出第 6、13、21 题文字要求，分问记录得分。暂不支持时清楚标为仅评计算，解释待复核。

## 验收

- [x] 只交正确数值不得显示整题全对。第 21 题仅给一个原因不能判解释完整。保持原题版本及各问依据。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-22 review snapshot

Offline only. V2 has 148 multi-part proposals, including three grading units in Q06 and two each in Q13 and Q21. Live mixed scoring and frontend changes remain open. See [V2 contract](../../../../../docs/question-bank.md).

## 混合题上线前验收

第 6、13 题各一个解释框，第 21 题两个原因框。计算整体占一个计分单元，数值字段内部等权。每个文字框另占一个单元。此权重为练习默认值，未采用官方考试分值。题库候选仍待教师审核。

- 临时 SQLite 复现旧版本读入，三题只交正确数值均为部分正确。原题、题源、版本和历史不变。
- 第 21 题 API 联测使用键盘算式，数值正确得 1/3，重试补一条正确原因得 2/3。验证文字类型、长度、刷新回显和评分标准隔离。
- 两次真实模型测试中，环境散热与周围空气散热判为重复，得 2/3。环境散热与加热水箱得满分。同义判断仍依赖模型。
- 395 项后端测试、33 项教学评估、前端 lint 和 build 通过。未进行浏览器人工验收。教师审核延期。
