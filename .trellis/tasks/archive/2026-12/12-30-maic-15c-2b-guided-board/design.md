# MAIC-15C-2B 技术设计

## Schema (`openmaic-guided-board/1`)

```json
{
  "schema": "openmaic-guided-board/1",
  "kp_id": "heat",
  "after_role": "intro",
  "title": "Deriving the heating formula P = I²R",
  "intro": "Watch each line appear from left to right as we derive it.",
  "lines": [
    {"id": "heading", "type": "text", "style": "heading", "parts": ["Deriving P = I²R"]},
    {"id": "power", "type": "latex", "parts": ["P", "=", "V", "I"]},
    {"id": "sub", "type": "latex", "parts": ["P", "=", "(I R)\\, I", "=", "I^2 R"]}
  ],
  "steps": [
    {"type": "speech", "text": "..."},
    {"type": "reveal", "target": "heading"},
    {"type": "reveal", "target": "power"},
    {"type": "focus", "target": "sub:4"},
    {"type": "speech", "text": "..."}
  ],
  "source_refs": ["/section#heat"],
  "question": {"prompt": "with R fixed, if I doubles, what happens to P?", "options": ["A) same", "B) 2 times", "C) 4 times", "D) 8 times"]}
}
```

- `lines[].type`: `latex`（parts 由 KaTeX 渲染）或 `text`；`style`: `heading|body|note|question|options|formula`（默认）。
- `target`: `line id`（reveal 整行逐项）或 `lineId:partIndex`（focus/reveal 单个 part）。
- 校验：唯一 line id；parts 非空字符串；steps 非空、类型/字段/target 存在；speech 不含 HTML 尖括号。

## 编译与动作

- `render_html(spec)`：把 lines 展开为静态 HTML（`<div class="line line-<style>" id="line-<id>">` + `<span class="part ..." id="part-<id>-<i>" data-latex="...">`），包含 `#board-progress` 隐藏 range（供 OpenMAIC wrapper 的 variable→target 映射）、`#laser` 指针、KaTeX hosted 资源与组件 JS。
- `compile_actions(spec)`：`speech` → native `speech`；`reveal` → `widget_reveal` target `#line-*`/`#part-*`；`focus` → `widget_highlight` target；顺序保持 spec 顺序（把 `reveal` 放在 `speech` 前可让动画与口述重叠）。
- Plan：`scene.type=interactive`，`content={type:interactive, html, url:"", widgetType:"diagram", widgetConfig:{type:"diagram"}}`；`evidence.action` = `interactive_experiment`，`targets` 以 `#board-progress` 开头（wrapper 按 variables 顺序映射 controls）随后全部 line/part id；`variables=[{name:"progress",min:0,max:N,step:1,default:0}]`；`constraints` 一条。`role="board"`，在 KP `after_role` 后插入，防重复。

## 组件前端行为

- CSS：`.part {opacity:0; clip-path: inset(0 100% 0 0)}`；`.part.revealed {animation: wipeIn .5s ...; opacity:1}`。
- JS：加载后渲染 KaTeX；监听 `REVEAL_ELEMENT`（整行按 260ms 节拍依次 reveal，单个 part 立即）、`HIGHLIGHT_ELEMENT`（focus 高亮+激光居中）、`SET_WIDGET_STATE`/range input（按 progress 显示前 n 个 part）；`#laser` 绝对定位在卡片内，reveal 时从 part 左缘扫到右缘，focus 时居中脉冲。
- wrapper 兼容：`openmaic_widget.mjs` 会注入 controls/receiveActions；`targets[0]=#board-progress` 满足 controls 映射，`[data-effect]` 样式用更高优先级覆盖或忽略；自定义消息监听在 wrapper 之前注册，保证动画由组件控制。
- 回退：KaTeX 未加载时保留 raw latex 文本；无 JS 时显示标题/简介；原生 `openmaic-board/1` 仍可用。

## 输出

- `data/openmaic.local/maic15-guided-board/preview.json`（新目录，源 `maic15-script` 不改）；`scripts/openmaic_guided_board_browser.mjs` 做真实浏览器验证与截图/录屏；fresh import 后给出干净观看 URL。
