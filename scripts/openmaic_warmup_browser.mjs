// Browser check for MAIC-15D-0 warm-up single concept check (isolated 3101 runtime).
// Requires MAIC_FOCUS=1 and scripts/openmaic_inject_warmup.mjs applied to /private/tmp/maic15b-native.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

assert.equal(process.env.MAIC_FOCUS, '1', 'Use MAIC_FOCUS=1 with the isolated 3101 runtime')
const { chromium, expect } = createRequire('/private/tmp/maic15b-native/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || 'data/openmaic.local/maic15-warmup')
const course = JSON.parse(readFileSync(dir + '/runtime.json'))[0]
const preview = JSON.parse(readFileSync(dir + '/preview.json')).courses[0]
const warmups = preview.plans.filter(plan => plan.role === 'warmup')
assert.equal(warmups.length, 1, 'exactly one warm-up scene')
const warmupPlan = warmups[0]
const warmupIndex = preview.plans.indexOf(warmupPlan) + 1
const practice = preview.plans[warmupIndex]
assert.equal(warmupPlan.kp_id, 'heat')
assert.equal(warmupPlan.scene.type, 'quiz')
assert.equal(warmupPlan.scene.content.questions.length, 1)
const question = warmupPlan.scene.content.questions[0]
assert.equal(question.type, 'single')
assert(question.options.length >= 2 && question.options.length <= 4)
for (const key of ['answer', 'analysis', 'commentPrompt']) assert(!(key in question), 'scene must not carry ' + key)
assert(warmupPlan.anchors?.length >= 1 && warmupPlan.anchors[0].selector && warmupPlan.anchors[0].quote)
assert.equal(practice.kp_id, 'heat')
assert.equal(practice.role, 'practice')
assert.equal(warmupPlan.warmup.formal_events, false)
const origin = 'http://127.0.0.1:3101'
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
const errors = []
const writes = []
const reads = []
let recording = false
page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)))
page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
page.on('request', request => {
  const url = new URL(request.url())
  if (url.origin !== origin) return
  if (request.method() === 'GET') reads.push(url.pathname)
  else if (!url.pathname.startsWith('/_next')) {
    const row = { method: request.method(), path: url.pathname, body: request.postData() || '',
                  phase: recording ? 'warmup' : 'navigation' }
    writes.push(row)
  }
})
const shot = name => page.screenshot({ path: dir + '/warmup-' + name + '.png' })
const results = {}
try {
  await page.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
  await page.goto(origin + '/classroom/' + course.id, { waitUntil: 'domcontentloaded', timeout: 120000 })
  const toolbar = name => page.locator('[data-toolbar-control="' + name + '"]:visible').first()
  const play = toolbar('play')
  const number = page.locator('[data-canvas-page-number]').first()
  await play.waitFor({ timeout: 60000 })
  await number.waitFor({ state: 'attached' })
  await page.waitForTimeout(900)
  if (await play.getAttribute('aria-label') === 'Pause') await play.click()
  const from = Number(await number.textContent())
  const step = Math.sign(warmupIndex - from)
  for (let i = from; i !== warmupIndex; i += step) {
    await toolbar(step > 0 ? 'next' : 'previous').click()
    await expect(number).toHaveText(String(i + step).padStart(2, '0'))
  }
  await expect(page.locator('[data-warmup]')).toBeVisible({ timeout: 30000 })
  await expect(page.locator('[data-quiz-submit]')).toHaveCount(0)
  assert.equal(await page.locator('[data-warmup-feedback]').count(), 0)
  await page.waitForTimeout(400)
  recording = true
  const writesAtStart = writes.length
  await shot('initial')
  results.initial = { page: warmupIndex, options: await page.locator('[data-warmup] button').count() }

  const option = label => page.getByRole('button', { name: new RegExp(label) })
  const expectFeedback = async (kind, text) => {
    const node = page.locator('[data-warmup-feedback]')
    await expect(node).toHaveAttribute('data-warmup-feedback', kind, { timeout: 5000 })
    await expect(node).toContainText(text)
  }
  await option('It doubles').click()
  await expectFeedback('incorrect', 'current is squared')
  await shot('wrong-b')
  results.wrongB = await page.locator('[data-warmup-feedback]').innerText()

  await option('It becomes four times as large').click()
  await expectFeedback('correct', 'four times as large')
  await shot('correct-c')
  results.correctC = await page.locator('[data-warmup-feedback]').innerText()

  await option('It stays the same').click()
  await expectFeedback('incorrect', 'cannot stay the same')
  await option('It becomes eight times as large').click()
  await expectFeedback('incorrect', 'cube law')

  await page.locator('[data-warmup-retry]').click()
  assert.equal(await page.locator('[data-warmup-feedback]').count(), 0)
  assert.equal(await page.locator('[data-warmup]').getAttribute('data-warmup-retries'), '1')
  await shot('retry')
  results.retry = { feedback: 0, retries: 1 }
  const interactionWrites = writes.slice(writesAtStart)
  const isCursor = w => w.path === `/api/v1/courses/${course.id}/progress` &&
    JSON.stringify(Object.keys(JSON.parse(w.body || '{}')).sort()) === JSON.stringify(['actionIndex', 'sceneId'])
  const interactionOther = interactionWrites.filter(w => !isCursor(w))
  assert.deepEqual(interactionOther, [], 'warm-up interactions must not send quiz/formal writes')
  results.interactionWrites = interactionWrites.map(w => ({ path: w.path, body: JSON.parse(w.body || '{}') }))
  recording = false

  await page.reload({ waitUntil: 'domcontentloaded' })
  await expect(page.locator('[data-toolbar-control="play"]:visible').first()).toBeVisible({ timeout: 60000 })
  await page.waitForTimeout(900)
  if (await page.locator('[data-toolbar-control="play"]:visible').first().getAttribute('aria-label') === 'Pause')
    await page.locator('[data-toolbar-control="play"]:visible').first().click()
  const current = Number(await page.locator('[data-canvas-page-number]').first().textContent())
  const s2 = Math.sign(warmupIndex - current)
  for (let i = current; i !== warmupIndex; i += s2) {
    await page.locator('[data-toolbar-control="' + (s2 > 0 ? 'next' : 'previous') + '"]:visible').first().click()
  }
  await expect(page.locator('[data-warmup]')).toBeVisible({ timeout: 30000 })
  assert.equal(await page.locator('[data-warmup-feedback]').count(), 0)
  assert.equal(await page.locator('[data-warmup]').getAttribute('data-warmup-retries'), '0')
  results.reload = { feedback: 0, retries: 0 }
  await shot('after-reload')

  const formalWrites = writes.filter(w => /quiz|formal|mastery|unlock|grade|answer_submitted/i.test(w.path + w.body))
  const nativeCursor = writes.filter(w => w.path === `/api/v1/courses/${course.id}/progress` &&
    JSON.stringify(Object.keys(JSON.parse(w.body || '{}')).sort()) === JSON.stringify(['actionIndex', 'sceneId']))
  const otherWrites = writes.filter(w => !nativeCursor.includes(w))
  assert.deepEqual(formalWrites, [], 'warm-up must not send formal/quiz writes')
  assert.deepEqual(otherWrites, [], 'unexpected non-GET writes during warm-up rehearsal')
  assert.deepEqual(errors, [])
  results.ok = true
  results.writes = writes
  results.nativePlaybackCursorWrites = nativeCursor.map(w => ({ path: w.path, body: JSON.parse(w.body) }))
  results.formalWrites = formalWrites
  results.otherWrites = otherWrites
  results.errors = errors
  results.url = origin + '/classroom/' + course.id
  results.questionVersion = warmupPlan.warmup.version
  results.anchors = warmupPlan.anchors
  console.log(JSON.stringify(results))
} catch (error) {
  await shot('failure').catch(() => {})
  results.ok = false
  results.error = String(error && error.message || error).slice(0, 600)
  results.writes = writes
  results.errors = errors
  console.log(JSON.stringify(results))
  process.exitCode = 1
} finally {
  await browser.close()
  writeFileSync(dir + '/warmup-check.json', JSON.stringify(results, null, 2))
}
