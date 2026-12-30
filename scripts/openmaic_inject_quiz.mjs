// Only patch the pinned disposable copy. Keep the native QuizSession lifecycle,
// replacing its shared owner store and grading transport for the preview fixture.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'

assert.equal(process.env.MAIC_FOCUS, '1', 'Quiz patches require the isolated 3101 copy')
function patch(path, digest) {
  const file = '/private/tmp/maic15b-native/' + path
  assert.equal(realpathSync(file), file)
  let src = readFileSync(file, 'utf8')
  assert.equal(createHash('sha256').update(src).digest('hex'), digest)
  return {
    replace(anchor, value) {
      assert.equal(src.split(anchor).length, 2, anchor)
      src = src.replace(anchor, () => value)
    },
    save() { writeFileSync(file, src) },
  }
}
const session = patch('lib/quiz/session.ts', 'c5b1dabb50675ce4ee1f0777ee4a6755b2c12ecf390b55719198b699a1e7b573')
const view = patch('components/scene-renderers/quiz-view.tsx', '2abf9e182c3f48043ec3faec58b8d32c9a5184033b8b25541558f4e4d8dbe616')
const fixture = execFileSync('python3', ['-m', 'app.openmaic_quiz'], { encoding: 'utf8' }).trim()
session.replace('export interface QuizSessionOptions {', `
export const previewQuiz = ${fixture};
export function blankValues(value?: string) {
  return value ? JSON.parse(value) as string[] : previewQuiz.blanks.map(() => '');
}
export interface QuizSessionOptions {
  preview?: QuizQuestion[];`)
session.replace('  async load(): Promise<void> {', `
  private binding?: Record<string, string>;
  private seq = 0;
  feedback: string | null = null;
  private pending = Promise.resolve();

  private previewEvent(kind: 'load' | 'draft' | 'submit') {
    const answers = this.state.answers;
    const { stageId, sceneId, preview } = this.options;
    const turn = this.turn;
    this.pending = this.pending.then(async () => {
      const token = sessionStorage.getItem('quiz-preview:' + stageId);
      if (!token || !preview || preview.length !== previewQuiz.questions.length ||
          preview.some((q, i) => {
            const expected = previewQuiz.questions[i];
            return q.id !== expected.id || q.type !== expected.type || q.question !== expected.question ||
              q.answer?.length || q.analysis || q.commentPrompt ||
              JSON.stringify(q.options?.map(o => [o.value, o.label]) ?? []) !==
              JSON.stringify(expected.options?.map(o => [o.value, o.label]) ?? []);
          })) throw Error();
      const body = kind === 'load' ? { kind, courseId: stageId, sceneId } : {
        ...this.binding, kind, seq: this.seq + 1,
        items: preview.map(q => {
          const raw = answers[q.id];
          const values = q.type === 'short_answer' ? blankValues(raw as string) : [];
          return { questionVersionId: q.id, type: q.type, answers: q.type === 'short_answer'
            ? previewQuiz.blanks.map(({ blankId, order, inputType }) =>
                ({ blankId, order, inputType, value: values[order] }))
            : q.options?.map(o => o.value).filter(v => toArray(raw).includes(v)) };
        }),
      };
      const res = await fetch('http://127.0.0.1:3097/quiz', {
        method: 'POST', redirect: 'error', credentials: 'omit', keepalive: true,
        headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw Error();
      const saved = await res.json();
      this.binding = saved.binding;
      this.seq = saved.seq;
      if (kind === 'draft' || turn !== this.turn) return;
      this.feedback = saved.feedback;
      if (saved.feedback) {
        this.set({ ...INITIAL, status: 'ready', phase: 'reviewing', answers: saved.answers, questions: preview });
      } else this.answer(saved.answers);
    }).catch(() => {
      if (turn === this.turn) this.set(kind === 'load' ? { status: 'error' } :
        { phase: 'answering', failure: 'QUIZ_PREVIEW_FAILED' });
    });
    return this.pending;
  }

  async load(): Promise<void> {
    if (this.options.preview) {
      this.closed = false;
      this.turn++;
      this.set({ ...INITIAL });
      return this.previewEvent('load');
    }`)
session.replace('  async refresh(): Promise<void> {', `  async refresh(): Promise<void> {
    if (this.options.preview) return;`)
session.replace('  private keep(): void {', `  private keep(): void {
    if (this.options.preview) return;`)
session.replace('    const write = async () => {', `    if (this.options.preview) {
      this.unsent = false;
      return this.previewEvent('draft');
    }
    const write = async () => {`)
session.replace("    this.set({ phase: 'submitting', answers, failure: null });", `
    this.set({ phase: 'submitting', answers, failure: null });
    if (this.options.preview) {
      this.unsent = false;
      return this.previewEvent('submit');
    }`)
view.replace('import { answersFor, QuizSession }', 'import { answersFor, QuizSession, previewQuiz, blankValues }')
view.replace('function useQuizSession({ sceneId, stageId }', 'function useQuizSession({ sceneId, stageId, questions }')
view.replace('      new QuizSession({', `      new QuizSession({
        preview: questions.some(q => previewQuiz.questions.some(p => p.id === q.id)) ? questions : undefined,`)
view.replace("  if (state.status === 'error') {", `  if (state.status === 'error' && questions.some(q => previewQuiz.questions.some(p => p.id === q.id))) {
    return <section className="p-6 text-gray-900 bg-white dark:text-gray-100 dark:bg-gray-900">
      <p>练习暂不可用，当前仅供阅读。</p>
      {questions.map(q => <p key={q.id} className="my-3">{q.question}</p>)}
      <button onClick={() => void session.load()}>重试</button>
    </section>;
  }
  if (state.status === 'error') {`)
view.replace('  }, [value]);\n\n  return (', `  }, [value]);

  if (question.id === previewQuiz.questions[2].id) {
    const fields = blankValues(value);
    return <QuestionCard question={question} index={index}>
      <div className="grid grid-cols-2 gap-3">
        {previewQuiz.blanks.map(({ blankId, prompt, order }) =>
          <label key={blankId} className="text-sm text-gray-800 dark:text-gray-100">{prompt}
            <input data-blank={blankId} value={fields[order]} readOnly={disabled} maxLength={512}
              className="block w-full rounded-lg border p-2 bg-white text-gray-900 dark:bg-gray-800 dark:text-gray-100"
              onChange={e => onChange(JSON.stringify(fields.map((v, i) => i === order ? e.target.value : v)))} />
          </label>)}
      </div>
    </QuestionCard>;
  }

  return (`)
view.replace('        const answer = answers[q.id];', `        const answer = answers[q.id];
        if (q.id === previewQuiz.questions[2].id) return blankValues(answer as string).every(v => v.trim());`)
view.replace('        onClick={onStart}', '        data-quiz-start onClick={onStart}')
view.replace('                onClick={() => void session.submit(locale, questions)}', '                data-quiz-submit onClick={() => void session.submit(locale, questions)}')
view.replace('                onClick={() => session.startOver()}', '                hidden={!!session.feedback} onClick={() => session.startOver()}')
view.replace('              <ScoreBanner score={score.earned}', `              {session.feedback ? <p data-quiz-replay className="text-gray-800 dark:text-gray-100">{session.feedback}</p> : <>
              <ScoreBanner score={score.earned}`)
view.replace('                onGradeAgain={() => void session.gradeAgain()}\n              />', '                onGradeAgain={() => void session.gradeAgain()}\n              /></>}')
view.replace("                  ? t('quiz.changed')", "                  ? t('quiz.changed') : failure === 'QUIZ_PREVIEW_FAILED' ? '未保存，请检查数值格式或刷新重试。'")
session.save()
view.save()
