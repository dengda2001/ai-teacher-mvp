# MAIC-15C-2C 通用板书主题/动画 token 与模板版本化

## 目标

让后续调整动画/视觉风格不需要改课程数据或按课程写代码：所有视觉与动效参数从模板硬编码改为声明式 token（全局默认 + spec 可选覆盖），模板版本/哈希进入产物元数据与版本。

## 要求

- `openmaic-guided-board/1` 向后兼容新增可选字段：
  - `theme`：`bg`、`fg`、`muted`、`accent`、`formula`、`questionBg`、`questionBorder`、`highlight`、`laser`、`laserCore`、`fontFamily`、`radius`；
  - `animation`：`reveal`（`wipe|fade`）、`revealMs`（100–3000）、`staggerMs`（0–2000）、`sweepMs`（0–2000）、`focusMs`（0–5000）、`pointer`（`laser|none`）。
- 默认值（`DEFAULT_THEME`/`DEFAULT_ANIMATION`）保持当前视觉；现有 spec（无 theme/animation）输出与行为不变。
- 模板 CSS 使用 CSS custom properties；theme 直接写到 card inline style 避免首帧闪烁；animation 通过内嵌 JSON config 驱动 JS 计时与 CSS 动画名（`wipe`/`fade`）；`pointer:none` 禁用激光。
- 校验严格：未知字段、非法类型/范围/枚举、可能注入 CSS/HTML 的字符必须拒绝。
- 模板版本与哈希：`TEMPLATE_VERSION` + 模板内容 sha256 写入 HTML meta 与 `plan.board`；模板变更会改变渲染 HTML/plan/版本，便于旧发布版本不可变与新版本重建。

## 验收

- [ ] 默认配置下 heat 现有 spec 无需修改即可编译，测试通过；默认行为不变。
- [ ] spec 覆盖 theme/animation 后，HTML card 变量/内嵌 config/动画类型/激光开关随之变化；非法覆盖被拒绝。
- [ ] `plan.board.template_version/template_sha256/spec_sha256` 存在，HTML meta 含模板版本。
- [ ] 单测 + 浏览器验证通过；不改任何课程内容或按课程分支。

## 非目标

- 不做课程特定视觉；不做教师后台 UI（后续 17/16 任务）；不改 schema 已有字段语义。
