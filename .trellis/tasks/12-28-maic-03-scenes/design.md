# 设计：KP/segment 到原生场景

## 边界与依赖

maic-02 提供权威教学状态、命令幂等和恢复契约；maic-03 只做 scene 规划、OpenMAIC DSL 生成/验证与播放编排，不拥有评分、补救、必答门槛或课程进度。版本固定 `de331b9`，原生 Stage/renderer/agent 是唯一展示实现。

## 数据契约

`KPInput`：`sourceRef[]`（教材原图/段落/版权来源）、`intent`、`relations[]`（输入→可观测输出→判定）、`predictionPrompt`、`feedbackRule`；interactive segment 另有 `variables[]`（范围/步长/默认值/单位）与 `constraints[]`，普通 slide 不虚构控件。

`SegmentPlan`：`kpId`、有序 `segmentId`、目标元素清单、scene 类型、讲稿、actions、widget schema、验证证据、状态 `draft|validated|rejected`。ID 由生成/存储层分配；播放器只接收当前 segment，不根据业务 ID 写特例。

## 生成与播放

1. 预检来源、目标、变量和关系；缺项返回结构化错误。
2. 以 KP 生成标准教案，再按 segment 生成 slide/interactive；原图优先重绘为可引用元素。
3. 生成后运行 DSL/schema、动作目标存在性、widget action 白名单、关系可验证性检查；自动检查通过即可用，复杂图只给复核建议。
4. 播放按 segment 状态执行：重点先 action 后 narration；spotlight 用于长讲解，laser 只做短强调；继承原生 `EFFECT_AUTO_CLEAR_MS=5000`、换页清理和 widget 300ms 传播缓冲。
5. 暂停/追问由 maic-02 保存 segment/action 断点；恢复从动作边界续播，不能用 Demo ID 或 wall-clock 代替状态。

## 失败与回退

任何 schema/目标/关系失败都保留错误证据并回退到最近 `validated` 版本；不得自动把未验证场景发布。生成器、播放器和 LangGraph 通过版本化接口隔离，原版课程可独立打开。

## 验证策略

单测覆盖契约和白名单；双课 fixture 覆盖变量/公式/交互；CLI 生成幂等；原版导出作为回归基线。桌面/移动截图、真实触摸、在线恢复交给 maic-09/Luna。
