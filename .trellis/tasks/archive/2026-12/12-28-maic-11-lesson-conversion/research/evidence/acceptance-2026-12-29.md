# MAIC-11 原始教案动画互动转换验收记录

日期：2026-12-29（本机 Asia/Shanghai）。本记录只保留脱敏课程 ID、viewport、测试结果和失败/修复摘要，不含密钥、学生数据或生产 URL。

## 结果

| 检查 | 结果 |
| --- | --- |
| conversion 专项测试 | 6/6 通过 |
| OpenMAIC 相关测试发现 | 62/62 通过 |
| 桌面 Runtime 浏览器验收 | physics_heat、maths_circles 2/2 通过（1440×960） |
| 移动 Runtime 浏览器验收 | physics_heat、maths_circles 2/2 通过（390×844，既有记录） |
| 第三页原始教案阅读场景 | 两课通过；maths 图片 8/8 加载，physics 正文可读 |

专项命令：

```bash
.venv/bin/python -m unittest -v tests.test_openmaic_conversion
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'
MAIC_DEVICE=desktop node scripts/openmaic_browser.mjs /tmp/maic11b-results
```

## 覆盖与边界

- 场景保留 source revision、source anchors、顺序、角色和 fallback revision；互动 pilot 复用已审核原互动，非 pilot walkthrough 按安全段落和原顺序生成。
- Runtime 执行播放/暂停/恢复、互动变量变化、四类 widget action、reading 第三页和恢复检查；桌面截图未发现裁切、遮挡或标题重叠阻断。
- 曾发现 `print-no-answers` 被 `answer` 私有规则误判为 private ancestor，已修复并新增回归测试 `test_print_preference_never_overrides_private_ancestors`。
- 仅为本机离线验收：不等同人工审核、生产 provider/API key、真机触摸、跨域认证、生产灰度或正式发布；MAIC-12 仍是 release gate。
