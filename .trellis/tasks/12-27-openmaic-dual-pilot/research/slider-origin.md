# 双课互动滑块来源记录

本记录只保留与互动控件来源有关的节选和提示，不是整章原 SVG，也不替代教材内容核对。

## 物理

- 物理原文没有 `range` 滑块；`physics-input.txt` 要求加入 **20Ω 电流滑块**。
- 生成器据此补充了电压读数与计时/能量窗口（`180s`）等联动显示。滑块及联动不是原文 SVG 的直接字段，应标记为生成器补充并在教师预览中核对。

## 数学

- 数学原文给出 `sectorA`：`10–180`、步长 `5`；`sectorR`：`1–12`。
- `maths-input.txt` 要求角度范围 `10–170` 并保持图形联动；实际生成课件使用步长 `1`、半径 `2–8`，另补充逐步高亮与目标角挑战。
- 以上范围变化、步长、半径限制、联动、高亮步骤和目标角挑战均属于 OpenMAIC 生成结果，不应回写为教材原始 SVG 规格。

## 上游模板提示

互动模板 [`interactive-actions/system.md` 第 54–70 行](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/packages/@openmaic/generation/templates/interactive-actions/system.md#L54-L70)规定四类 widget 及目标可见规则。复核时应区分：教材原图/参数、`physics-input.txt` 或 `maths-input.txt` 的明确要求，以及生成器依据模板补出的互动控件和验收目标。
