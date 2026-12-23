import type { ReportAttempt, TeacherReport, TeacherRoster } from './contract'

export const demoRoster: TeacherRoster = {
  students: [{ id: '1', display_name: '林澈' }, { id: '2', display_name: '周宁' }],
  chapters: [
    { id: 'heat', title: '电流的热效应', subject: '物理' },
    { id: 'motion', title: '直线运动', subject: '物理' },
  ],
}

export function demoReport(student_id: string, chapter_id: string): TeacherReport {
  const base: ReportAttempt = {
    lesson_id: '1', question_id: '1', attempt: 1, at_ms: Date.UTC(2026, 11, 20, 10),
    stem: '一个 36 W 的电暖器工作 4 分钟，消耗多少焦耳的电能？写出计算过程。',
    submitted: '36 × 4 = 144 J', support: 'independent', verdict: 'incorrect',
  }
  const empty = student_id === '2' || chapter_id === 'motion'
  if (empty) return {
    student_id, chapter_id, totals: {},
    points: (chapter_id === 'motion' ? ['速度与位移', '加速度'] : ['电能与时间', '电功率']).map((title, i) => ({
      id: String(i), title, explanation_only: false, explained: false,
      status: 'untested', suggestion: '先安排一道独立短题，了解学生的思路。', attempts: [],
    })),
  }
  return {
    student_id, chapter_id, totals: { independent: 1, assisted: 1, incorrect: 1, pending: 1 },
    points: [
      {
        id: '1', title: '电能与时间', status: 'incorrect', explained: true, explanation_only: false,
        suggestion: '让学生逐项标注单位，核对时间换算后再代入。',
        attempts: [{ ...base, diagnosis: { category: 'unit', status: 'revised', source: 'clarification', evidence: '我把 4 分钟直接当成了 4 秒' } }],
      },
      {
        id: '2', title: '电功率', status: 'assisted', explained: true, explanation_only: false,
        suggestion: '撤去提示，换一组电压与电流，让学生独立计算。',
        attempts: [{ ...base, question_id: '2', stem: '电压 12 V，电流 3 A，功率是多少？', submitted: '12 × 3 = 36 W', support: 'hint', verdict: 'correct' }],
      },
      {
        id: '3', title: '欧姆定律', status: 'independent', explained: true, explanation_only: false,
        suggestion: '隔天用一道新题验证能否迁移。',
        attempts: [{ ...base, question_id: '3', stem: '电压 12 V，电流 3 A，电阻是多少？', submitted: '4 Ω', verdict: 'correct' }],
      },
      {
        id: '4', title: '输电损耗', status: 'pending', explained: true, explanation_only: false,
        suggestion: '先核对原答，暂不作错因判断。',
        attempts: [{ ...base, question_id: '4', stem: '为什么远距离输电要用高电压？', submitted: '在功率相同的情况下，电压高，电流就小，输电线上的发热也更少。', verdict: 'needs_judge' }],
      },
      {
        id: '5', title: '家庭电路布局', status: 'explained', explained: true, explanation_only: true,
        suggestion: '请学生口述电路中火线与零线的作用。', attempts: [],
      },
      {
        id: '6', title: '保险丝与断路器', status: 'untested', explained: false, explanation_only: false,
        suggestion: '先安排一道独立短题，了解学生的思路。', attempts: [],
      },
    ],
  }
}
