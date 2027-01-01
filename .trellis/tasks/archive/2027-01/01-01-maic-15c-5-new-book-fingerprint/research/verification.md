# MAIC-15C-5 验收记录

2027-01-01

- 三组专项单测：`tests.test_openmaic_visual_source`、`tests.test_openmaic_svg`、`tests.test_openmaic_visual_plan` 共 10/10 通过。
- 真实来源生成：`heat {'status': 'no_image', 'fallback': 'retain_original'}`；`filament {'status': 'preview'}`；`circles {'status': 'preview'}`。无图与损坏/不可解码必须区分；heat 保留原图路径，不伪造新图。
- 全量 OpenMAIC 回归：`python -m unittest discover -s tests -p 'test_openmaic*.py'`，147 tests，全部通过。
- 图像浏览器验收：`openmaic_visual_source_browser.mjs` 对 filament/circles 的 1440 与 390 视口均 decoded and aspect checked。
- 边界：PNG 仅作受限来源格式；输出必须经过教师审核后才可发布。没有讲稿引用时不朗读来源文字；几何/长宽比检查通过不代表语义正确，仍需教师人工核对。额度不足时不启动 15C-6。
