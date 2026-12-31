// MAIC-15D-0: local-only warm-up single question in the disposable 3101 runtime.
// Run after scripts/openmaic_inject_quiz.mjs on the isolated runtime copy.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'

assert.equal(process.env.MAIC_FOCUS, '1', 'Warm-up patches require the isolated 3101 copy')
const root = '/private/tmp/maic15b-native/'
function patch(path, digest) {
  const file = root + path
  assert.equal(realpathSync(file), file)
  let src = readFileSync(file, 'utf8')
  if (src.includes('// MAIC15D0')) return { save() {} }
  assert.equal(createHash('sha256').update(src).digest('hex'), digest, path)
  return {
    replace(anchor, value) {
      assert.equal(src.split(anchor).length, 2, anchor)
      src = src.replace(anchor, () => value)
    },
    save() { writeFileSync(file, src) },
  }
}
const fixture = execFileSync('.venv/bin/python', ['-m', 'app.openmaic_warmup'], { encoding: 'utf8' }).trim()
const session = patch('lib/quiz/session.ts', '6840bdfcde97078ff9f915adc263fdb04e5fd014a92be8eee159b44b5fca7899')
session.replace('export const previewQuiz = ', `// MAIC15D0\nexport const warmupQuiz = ${fixture};\nexport const previewQuiz = `)
session.save()

const view = patch('components/scene-renderers/quiz-view.tsx', 'b6cc3b55b8f6d18e50d65edfa255463f874f87505811b122b57c81d7d06964b6')
view.replace("import { answersFor, QuizSession, previewQuiz, blankValues } from '@/lib/quiz/session';",
  "import { answersFor, QuizSession, previewQuiz, blankValues, warmupQuiz } from '@/lib/quiz/session';")
view.replace('export function QuizView(props: QuizViewProps) {\n  return <QuizPage key={`${props.stageId}:${props.sceneId}`} {...props} />;\n}',
`// MAIC15D0
function WarmupQuiz({ questions }: QuizViewProps) {
  const [selected, setSelected] = useState<string | undefined>(undefined);
  const [retries, setRetries] = useState(0);
  const question = questions.length === 1 ? questions[0] : undefined;
  const expected = warmupQuiz;
  const matches = !!question && question.type === 'single' && question.id === expected.id &&
    question.question === expected.question &&
    JSON.stringify(question.options?.map((o) => [o.value, o.label]) ?? []) ===
      JSON.stringify(expected.options.map((o) => [o.value, o.label]));
  if (!matches || !question) {
    return <section data-warmup-invalid className="p-8 text-sm text-gray-700 dark:text-gray-200">
      Warm-up question is not available for this version.
    </section>;
  }
  const feedback = selected ? expected.feedback[selected] : undefined;
  const result = selected && feedback ? {
    questionId: question.id,
    correct: feedback.correct,
    status: feedback.correct ? ('correct' as const) : ('incorrect' as const),
    earned: 0,
  } : undefined;
  const reviewQuestion: QuizQuestion = selected ? { ...question, answer: [expected.correct] } : question;
  return (
    <div className="w-full h-full overflow-y-auto p-6 sm:p-8" data-warmup="1" data-warmup-retries={retries}>
      <div className="max-w-3xl mx-auto space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-violet-600 dark:text-violet-300">Quick check · not graded</p>
            <p className="text-xs text-gray-500 dark:text-gray-400">Warm-up before practice — try as often as you like.</p>
          </div>
          {selected && <button type="button" data-warmup-retry onClick={() => { setSelected(undefined); setRetries((n) => n + 1); }} className="rounded-lg border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-700 dark:border-gray-600 dark:text-gray-200">Try again</button>}
        </div>
        <SingleChoiceQuestion question={reviewQuestion} index={0} value={selected} onChange={(value) => setSelected(value)} result={result} />
        {feedback && <div role="status" data-warmup-feedback={feedback.correct ? 'correct' : 'incorrect'} className={cn('rounded-2xl border p-4 text-sm', feedback.correct ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-100' : 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-900/30 dark:text-amber-100')}>
          <p className="font-semibold">{feedback.correct ? 'Correct — the principle' : 'Not quite — the misconception'}</p>
          <p className="mt-1">{feedback.text}</p>
        </div>}
        <p className="text-xs text-gray-500 dark:text-gray-400">Local feedback only: no score, mastery, progress or unlocking is recorded.</p>
      </div>
    </div>
  );
}

export function QuizView(props: QuizViewProps) {
  if (props.questions.length === 1 && props.questions[0]?.id === warmupQuiz.id) return <WarmupQuiz {...props} />;
  return <QuizPage key={\`\${props.stageId}:\${props.sceneId}\`} {...props} />;
}`)
view.save()
console.log('warmup patch applied')
