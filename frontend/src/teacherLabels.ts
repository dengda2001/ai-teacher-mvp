export const RULE_LABELS: Record<string, string> = {
  missing_stem: '缺题干',
  missing_answer: '缺参考答案',
  invalid_answer_spec: '评分规格无效',
  unscorable_item: '不可评分',
  manual_drawing_grading: '需人工评图',
  multi_subpart_without_rubric: '多小问缺评分点',
  wide_tolerance: '容差过宽',
  missing_media_asset: '媒体缺失',
  seed_value_missing_from_source: '答案值未在原文出现',
  extracted_spec_mismatch: '提取规格不一致',
  intermediate_fields: '含中间字段',
  short_text_without_rubric: '短答无显式评分点',
  visual_reference_unbound: '题干提到图示但未绑定题图',
  review_missing: '缺少审核记录',
  declared_exception: '声明为例外',
  review_rules: '规则检查',
}

export function ruleLabel(rule: string): string {
  return RULE_LABELS[rule] ?? rule
}

export function formatTime(ms: number | null | undefined): string {
  if (!ms) return '—'
  return new Date(ms).toLocaleString('zh-CN', { hour12: false })
}
