# MAIC-15C-2C 验证记录

日期：2026-12-30。范围：guided-board 主题/动画 token 与模板版本化；不改任何课程内容/spec。

## 实现

- 模板 `content/openmaic_boards/guided_board.template.html`：CSS 改为 CSS custom properties（`--board-bg/fg/muted/accent/formula/question-bg/question-border/highlight/laser/laser-core/font/radius`、`--reveal-ms`）；`data-reveal=wipe|fade` 选择动画；JS 读取 `<script id="guided-board-config">` 的 animation 配置（staggerMs/sweepMs/focusMs/pointer）；`pointer:none` 关闭激光；`<meta name="guided-board-template" content="guided-board-template/1">`。
- `app/openmaic_guided_board.py`：`openmaic-guided-board/1` 新增可选 `theme`/`animation`（严格白名单与范围校验，拒绝 `;{}<>\\` 注入字符）；`DEFAULT_THEME`/`DEFAULT_ANIMATION` 保持现有视觉；`template_fingerprint()`（版本 + 模板 sha256 前 16 位）、`spec_fingerprint()`；`plan.board` 写入 `template_version/template_sha256/spec_sha256`，HTML 写入主题变量与 config JSON。
- `tests/test_openmaic_guided_board.py`：新增 token/版本测试（默认值、覆盖生效、非法值拒绝、版本/哈希元数据、spec 哈希变化）。

## 结果

- `tests.test_openmaic_guided_board` 7 项通过；OpenMAIC 专项 120 项通过；全量 665 项通过。
- 现有 heat spec（未加 theme/animation）无需修改：重新构建 30 页预览（15 actions），defaults 渲染与行为保持；浏览器验收 `ok=true`、20 parts 逐项出现、激光位置变化、停在问题页、无 JS 错误。
- 干净观看地址（fresh import）：`http://127.0.0.1:3091/classroom/ace6c352-1c76-4738-a0dd-e97cfe178cc7?scene=i3tH0FHTzNhS1HB4POX-C`（初始 20 parts 全隐藏 / 0 revealed / Play）。
- 后续改风格：改模板（全局）或 spec 的 `theme`/`animation`（局部覆盖）；模板变化会改变 HTML/plan/模板哈希，revision 自动变化，旧发布版本保持不可变。

## 边界

- 未做教师后台 UI/批量重建流水线（后续 16/17）；未做数学/化学 spec（15C-2 主线）；未做 TTS/点击选项分支。
