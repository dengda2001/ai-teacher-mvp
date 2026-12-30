// Requires the isolated 3101 runtime prepared with openmaic_inject_quiz.mjs.
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { createInterface } from 'node:readline'

assert.equal(process.env.MAIC_FOCUS, "1", "Use MAIC_FOCUS=1 with the isolated 3101 runtime")
const dir = mkdtempSync('/private/tmp/maic15b-quiz-')
console.log(dir)
const python = '.venv/bin/python'
const fixture = execFileSync(python, ['-m', 'scripts.openmaic_quiz'])
writeFileSync(dir + '/input.json', fixture)
execFileSync(process.execPath, ['scripts/openmaic_runtime.mjs', dir + '/input.json', dir], { stdio: 'inherit' })
const [course] = JSON.parse(readFileSync(dir + '/runtime.json'))
const require = createRequire('/private/tmp/maic15b-native/package.json')
const { chromium, expect } = require('@playwright/test')
const JSZip = require('jszip')
const original = JSON.parse(fixture).courses[0].plans[0].scene.content.questions
const zip = await JSZip.loadAsync(readFileSync(dir + '/physics_heat.maic.zip'))
const manifest = JSON.parse(await zip.file('manifest.json').async('string'))
assert.deepEqual(manifest.scenes[0].content.questions.map(q => q.id), original.map(q => q.id))
const server = spawn(python, ['-m', 'scripts.openmaic_quiz', dir], { stdio: ['ignore', 'pipe', 'inherit'] })
let browser
try {
  const { value: token } = await createInterface({ input: server.stdout })[Symbol.asyncIterator]().next()
  assert(token)
  browser = await chromium.launch({ channel: 'chrome' })
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' })
  const origin = 'http://127.0.0.1:3101'
  const endpoint = 'http://127.0.0.1:3097/quiz'
  await page.addInitScript(({ origin, id, token }) => {
    if (location.origin === origin && window === window.top) sessionStorage.setItem('quiz-preview:' + id, token)
  }, { origin, id: course.id, token })
  const events = []
  const leaked = []
  page.on('request', request => {
    if (request.url() === endpoint && request.method() === 'POST') events.push(request.postDataJSON())
    if (request.url().includes('/quizzes') && request.method() !== 'GET') leaked.push(request.method())
  })
  page.on('pageerror', error => console.error(error.message))
  const shot = name => page.screenshot({ path: dir + '/' + name + '.png' })
  const waitEvent = kind => page.waitForResponse(r => r.url() === endpoint && r.request().method() === 'POST'
    && r.request().postDataJSON().kind === kind && r.ok())
  await page.goto(origin + '/classroom/' + course.id, { waitUntil: 'domcontentloaded', timeout: 120000 })
  await page.locator('[data-quiz-start]').click({ timeout: 90000 })
  const choice = label => page.getByRole('button', { name: new RegExp(label) })
  const blank = id => page.locator('[data-blank="' + id + '"]')
  const submit = page.locator('[data-quiz-submit]')
  await choice('四倍').click()
  await choice('通电时间').click()
  await choice('电阻').click()
  await shot('choices')
  const draft = page.waitForResponse(r => r.url() === endpoint && r.request().method() === 'POST'
    && r.request().postDataJSON().items?.[2].answers[0].value === 'I²Rt' && r.ok())
  await blank('formula').fill('I²Rt')
  await draft
  await expect(submit).toBeDisabled()
  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(blank('formula')).toHaveValue('I²Rt', { timeout: 30000 })
  await blank('heat').fill('160')
  await blank('unit').fill('J')
  await blank('reason').fill('还需要质量与比热容等条件')
  await shot('blanks')
  const submitted = waitEvent('submit')
  await submit.click()
  const response = await (await submitted).json()
  const replay = page.locator('[data-quiz-replay]')
  await expect(replay).toHaveText('已保存练习回答，不计入成绩。')
  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(replay).toHaveText(response.feedback, { timeout: 30000 })
  await shot('review')
  await blank('reason').scrollIntoViewIfNeeded()
  await expect(blank('reason')).toHaveValue('还需要质量与比热容等条件')
  await expect(blank('reason')).toHaveAttribute('readonly', '')
  await shot('review-blanks')
  const submissions = events.filter(e => e.kind === 'submit')
  assert.equal(submissions.length, 1)
  assert.deepEqual(submissions[0].items.map(i => i.answers).slice(0, 2), [['B'], ['A', 'B']])
  assert.deepEqual(submissions[0].items[2].answers.map(a => a.inputType), ['expression', 'numeric', 'unit', 'text'])
  assert.deepEqual(leaked, [])
  writeFileSync(dir + '/events.json', JSON.stringify({ events, response }, null, 2), { mode: 0o600 })
  console.log('Native Quiz draft, submit and review OK')
} finally {
  server.kill()
  await browser?.close()
}
