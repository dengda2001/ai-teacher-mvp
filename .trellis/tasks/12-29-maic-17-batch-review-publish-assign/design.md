# MAIC17 设计

状态流为 `candidate → reviewed → published → assigned`，每步使用事务和幂等键；preview-only、阻断项、过期 revision 均拒绝推进。教师审核与学生读取使用独立权限边界，撤销写入可追溯事件。
