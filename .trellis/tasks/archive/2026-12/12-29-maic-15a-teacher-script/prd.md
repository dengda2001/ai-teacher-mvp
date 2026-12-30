# MAIC-15A 让教师围绕原文讲清一个问题

依赖 MAIC-15。保留三课旧预览作对照，先用 New Book 第 23 章电流热效应做完整样课。以下为设计与未来验收要求。

## 讲稿如何生成

- 对照固定版 OpenMAIC de331b9 的 packages/@openmaic/generation/templates/slide-actions/system.md 第 123–165 行。教师负责展开原因、过渡、示范和反馈。同一节课只开场一次。单教师口吻，不能把学生的台词编进讲稿。
- 教案保持可见。按教学意图选择一句、几句、图中一个部位或公式中的一个符号。可以跳过标题、编号、表格逐行读数。重点句必须能回指来源。原文、屏幕动作、独立口述和预期理解分别保存。
- 生成时提供本段上下文、上一段结论、下一问题、已学概念与常见误区。短引原词后马上解释。定义要说明边界，公式要说明条件及变量关系，图要告诉学生观察何处。按需使用类比、反例、生活经验和推导，不给每段硬套同一个套路。
- 替换 scripts/openmaic_pilot.py 的短阅读指令限制与 app/openmaic_conversion.py 中直接朗读 quote 的默认路径。按课堂语言自然表达，句子长短随难点变化。不得把教师答案、学生隐私传给生成器。新事实须能核查，类比标出局限。失败保留上一版本并报告未讲清的锚点。
- 基础讲稿可以缓存。现场回应只依据本人的真实回答、操作和已讲内容生成，禁止把某个学生的回答写入共享课件。

## 试讲样例

学生看到 “Current transfers energy to a conductor.”。老师先指壶里的电热丝，再指电源线。

> The same current passes through both of these. So why does the element heat the water while the lead stays relatively cool?

指向晶格图，逐步呈现电子运动与晶格振动。

> Watch the atoms around this electron. The electric field gives energy to the moving charges. As they interact with the lattice, the atoms vibrate more. That’s where the heating comes from.

回到壶与电源线的对照。指出相同电流下，电热丝电阻较大，每秒转移的能量更多。再自然转入“同一根电阻丝，改变电流又会怎样”。

## 验收

- [ ] 逐段交付原文、讲稿、对应画面、学生应能解释的问题。人工听审开场、机制、实验、公式和例题。每个关键段落至少解决一个读完原文仍可能有的疑问。
- [ ] 逐字复读、换词复述、泛泛要求学生读一读、虚构学生反应、无依据表扬均打回。保留必要术语和公式引用，文本相似度只作筛查。
- [ ] 与旧版同段盲听比较。教师能指出新增加的解释、纠正的误区和衔接下一步的理由。记录不通过片段，局部重做后复核。
