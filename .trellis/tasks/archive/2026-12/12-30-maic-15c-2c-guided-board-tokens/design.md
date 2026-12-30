# MAIC-15C-2C 技术设计

## Token 结构

```json
{
  "theme": {
    "bg": "#ffffff", "fg": "#153655", "muted": "#52667a", "accent": "#0f5c55",
    "formula": "#0f172a", "questionBg": "#f0f7ff", "questionBorder": "#0f766e",
    "highlight": "#f59e0b", "laser": "#f97316", "laserCore": "#dc2626",
    "fontFamily": "system-ui", "radius": "16px"
  },
  "animation": {
    "reveal": "wipe", "revealMs": 500, "staggerMs": 260,
    "sweepMs": 440, "focusMs": 2400, "pointer": "laser"
  }
}
```

- 校验：theme 值非空字符串、长度 ≤ 120、不允许 `; { } < >` 与反斜杠；radius/fontFamily 同样限制；animation 数值范围与枚举严格。
- `config(spec)` 返回合并后的 `{theme, animation}`；`render_html` 把 theme 写入 card 的 inline CSS custom properties，并把 `{theme, animation, templateVersion}` 作为 JSON 嵌入 `<script id="guided-board-config" type="application/json">`（转义 `<`）。
- 模板 CSS 使用 `var(--board-bg)` 等；`data-reveal="wipe|fade"` 选择动画；JS 从 config 读取 `staggerMs/sweepMs/focusMs/pointer` 并控制激光显示与时长。
- 模板版本：`TEMPLATE_VERSION = "guided-board-template/1"`；`template_sha256` 为模板文件字节 sha256 前 16 位；HTML `<meta name="guided-board-template" content="...">`；`plan.board` 写入 `template_version`、`template_sha256`、`spec_sha256`。由于 plan 内容进入 course_version，模板变更自动产生新版本。
