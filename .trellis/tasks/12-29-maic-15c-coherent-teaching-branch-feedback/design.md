# MAIC-15C 技术设计

## 连续播放（已确认的原生约束）

- 原生 `autoPlayLecture` 默认关闭；打开后也只对 `slide` 场景生效，`interactive` / `quiz` / `pbl` 播完一定 hold（`PlaybackChromeRoot.tsx` onComplete、`lib/standalone-player/playback/controller.ts`）。
- 当前 intro 为 slide，reading / practice / simulation 为 interactive。实现“首句结束无需再点播放”时，由桥接层在普通讲解场景（非等待点）动作完成后发送受控的下一场景导航（或同等课堂壳机制），并把“自动推进”与“等待学生/必答 gate”区分开；等待点保持原生 hold 并写入 `waitState`。
- 不接受把自动续播实现为播放进度写教学进度、伪造 `cue_user`/回答或绕过 gate 的做法；无语音密钥时按字幕节奏自动推进。

## 分支状态机

课堂在 `teaching → waiting_for_student → received → resuming` 间流转；`timeout`、`disconnect` 和 `reconnect` 是可恢复事件，不是判题结果。每个等待点由 `resumeToken` 和版本化锚点绑定，事件幂等且拒绝乱序。

## 权限边界

桥接层检查学生/教师角色、分配关系、发布版本、会话和 token。OpenMAIC 仅呈现分支结果；LangGraph 独占正式回答、verdict、补救、进度和证据写入。

## 失败回退

无法恢复时保留草稿并回到最近已验证锚点；不得自动提交、解锁必答或播放旧音频。教师只能查看脱敏证据，不能替学生提交。
