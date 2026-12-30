# MAIC-15C-2A 物理 heat 动态板书首版

本任务是 MAIC-15C-2 的首个垂直切片，用真实课堂验证“老师边讲边在屏幕上写出公式、逐行浮现、停下来提问”的体验，不等待 15C 完整分支收尾；不改变教材原题、知识路径、正式题型或 LangGraph 判分。

## 要解决的问题

当前 15A 的 physical heat 样课虽然讲稿已经自然，但学生看到的主内容仍是整页教材文字（reading 页）和静态题卡，体验接近电子书。OpenMAIC 原生白板动作（`wb_open`、`wb_draw_text`、`wb_draw_latex`、`wb_draw_line`）能逐块动画出现公式/文字，配合 `speech` 字幕、`spotlight`/`laser` 指向，才像真实老师在板书推导。

## 范围

- 仅物理 `heat` 知识点：在原有 intro 之后插入一页 `board` slide 场景；其他场景、其他知识点、数学/化学保持不动。
- 使用 OpenMAIC 原生动作：`speech`、`spotlight`、`laser`、`wb_open`、`wb_draw_text`、`wb_draw_latex`、`wb_draw_line`；不新增自定义渲染器。
- 推导步骤：`P = VI`（功率定义）→ `V = IR`（欧姆定律）→ `P = (IR)I = I²R`（代入）逐行板书；最后用橙线强调并写出恒阻条件；末尾在板书上留下 4 选 1 思考题（A 不变 / B 2 倍 / C 4 倍 / D 8 倍），讲稿请学生先选再说明理由。
- 不提前在板书上标出正确选项或答案；不修改原教材题干/答案；不产生正式提交、判分、掌握度或解锁。
- 产出新预览目录 `data/openmaic.local/maic15-board/`，旧 `maic15-script` / `maic15` 预览保持不变。

## 验收（本次已完成）

- [x] `python -m scripts.openmaic_board_preview` 生成 30 页预览（heat intro 后新增 board 页），通过 native `_validate_scene`。
- [x] `openmaic_runtime.mjs` 导入运行时成功，页面停在第 2 页板书场景。
- [x] 浏览器播放可见白板打开、3 条公式按 `P=VI` → `V=IR` → `P=(IR)I=I²R` 逐条出现、橙线强调、恒阻条件、thinking question 与四个选项；讲完后播放器停在‘Play’（结束该页），等待学生操作。
- [x] 页面无 JS 错误；不包含正确选项/答案文本。
- [x] 单元测试覆盖动作顺序、原生字段校验、插入位置/幂等、源文档不变、非法动作拒绝。

## 后续（不在本次范围）

- 把板书中的思考题接入 15C 的 `cue_user`/等待恢复/真实分支反馈（当前仅板书+口述提问，页面结束即停住）。
- 扩展到数学（New Book 真实扇形原图 + 遮罩/指向/表格步骤）与化学，推广到全部知识点。
- 将整页 reading 改为分段讲解页，原文作为常驻参考；接入 TTS 旁白。
