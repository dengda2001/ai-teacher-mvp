# MAIC-15C 技术设计

## 分支状态机

课堂在 `teaching → waiting_for_student → received → resuming` 间流转；`timeout`、`disconnect` 和 `reconnect` 是可恢复事件，不是判题结果。每个等待点由 `resumeToken` 和版本化锚点绑定，事件幂等且拒绝乱序。

## 权限边界

桥接层检查学生/教师角色、分配关系、发布版本、会话和 token。OpenMAIC 仅呈现分支结果；LangGraph 独占正式回答、verdict、补救、进度和证据写入。

## 失败回退

无法恢复时保留草稿并回到最近已验证锚点；不得自动提交、解锁必答或播放旧音频。教师只能查看脱敏证据，不能替学生提交。
