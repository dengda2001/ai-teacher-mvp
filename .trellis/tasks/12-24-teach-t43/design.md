# 可复用备课计划设计

入口　llm/planner.py、runtime/teaching/plan.py、runtime/teaching/segment_assets.py、infra/sqlite

导入后独立生成与校验计划。沿用既有分段和素材校验，区分章节共享计划与课次执行状态。

T43 计划草案校验后原子发布，保存输入摘要与前一版本引用。空计划沿用原顺序。
