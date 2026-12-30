// Browser check for the MAIC-15C-2B guided-board interactive component.
// Run after openmaic_runtime.mjs imported data/openmaic.local/maic15-guided-board/preview.json.
// Note: playing mutates the runtime stage state; re-import for a fresh viewing URL.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || 'data/openmaic.local/maic15-guided-board')
const course = JSON.parse(readFileSync(dir + '/runtime.json'))[0]
const preview = JSON.parse(readFileSync(dir + '/preview.json')).courses[0]
const boardPlan = preview.plans.find(plan => plan.kp_id === 'heat' && plan.role === 'board')
assert(boardPlan, 'guided board plan missing')
const boardIndex = preview.plans.indexOf(boardPlan) + 1
const totalParts = boardPlan.board.parts
const origin = 'http://127.0.0.1:3091'
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
const errors = []
page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)))
page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
const shot = name => page.screenshot({ path: dir + '/guided-' + name + '.png' })
const results = { timeline: [] }
try {
  await page.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
  const tool = name => page.locator('[data-toolbar-control="' + name + '"]:visible').first()
  const play = tool('play')
  const number = page.locator('[data-canvas-page-number]').first()
  const toggle = async label => {
    await expect(async () => {
      if (await play.getAttribute('aria-label') !== label) await play.click()
      await expect(play).toHaveAttribute('aria-label', label, { timeout: 1800 })
    }).toPass({ timeout: 12000 })
  }
  const go = async target => {
    const from = Number(await number.textContent())
    const step = Math.sign(target - from)
    for (let i = from; i !== target; i += step) {
      await tool(step > 0 ? 'next' : 'previous').click()
      await expect(number).toHaveText(String(i + step).padStart(2, '0'))
    }
  }
  await page.goto(origin + '/classroom/' + course.id, { waitUntil: 'domcontentloaded', timeout: 120000 })
  await play.waitFor({ timeout: 60000 })
  await number.waitFor({ state: 'attached' })
  await page.waitForTimeout(900)
  await toggle('Play')
  await go(boardIndex)
  await page.waitForTimeout(500)
  let frame
  await expect.poll(async () => {
    for (const f of page.frames()) if (await f.locator('#board-progress').count()) { frame = f; return true }
    return false
  }, { timeout: 20000 }).toBe(true)
  const state = () => frame.evaluate(() => ({
    parts: document.querySelectorAll('.part').length,
    revealed: document.querySelectorAll('.part.revealed').length,
    katex: document.querySelectorAll('.katex').length,
    laser: !document.getElementById('laser')?.hidden,
    laserLeft: document.getElementById('laser')?.style.left || '',
    question: document.querySelector('#line-question')?.innerText || '',
    options: document.querySelector('#line-options')?.innerText || '',
  }))
  const initial = await state()
  assert.equal(initial.parts, totalParts)
  assert.equal(initial.revealed, 0, 'no part should be visible before play')
  assert(initial.katex >= 13, 'KaTeX should render latex parts')
  assert.equal(initial.laser, false)
  await shot('initial')
  await toggle('Pause')
  const t0 = Date.now()
  let last = -1
  let laserLefts = new Set()
  for (let i = 0; i < 500; i++) {
    await page.waitForTimeout(150)
    const s = await state()
    if (s.revealed !== last) {
      results.timeline.push({ atMs: Date.now() - t0, revealed: s.revealed, laserLeft: s.laserLeft })
      last = s.revealed
    }
    if (s.laser) laserLefts.add(s.laserLeft)
    if (s.revealed === 1) await shot('heading')
    if (s.revealed === 5) await shot('power')
    if (s.revealed === 9) await shot('ohm')
    if (s.revealed === 14) await shot('sub')
    if (s.revealed === totalParts) await shot('question')
    if (s.revealed === totalParts && (await play.getAttribute('aria-label')) === 'Play') break
  }
  const final = await state()
  assert.equal(final.revealed, totalParts, 'all parts should reveal')
  assert(final.question.includes('Think first'), 'question must be shown')
  for (const option of ['A) same', 'B) 2 times', 'C) 4 times', 'D) 8 times']) {
    assert(final.options.includes(option), 'missing option ' + option)
  }
  assert(laserLefts.size >= 4, 'laser should follow multiple parts')
  assert(!/correct answer|the answer is/i.test(final.question + final.options), 'answer must not be revealed')
  assert.equal(await play.getAttribute('aria-label'), 'Play', 'should stop on question page')
  await page.waitForTimeout(800)
  await shot('end')
  results.ok = true
  results.totalParts = totalParts
  results.laserPositions = [...laserLefts].slice(0, 8)
  results.url = origin + '/classroom/' + course.id
  results.boardIndex = boardIndex
  results.errors = errors
  assert.deepEqual(errors, [])
  console.log(JSON.stringify(results))
} catch (error) {
  await shot('failure').catch(() => {})
  results.ok = false
  results.error = String(error && error.message || error).slice(0, 600)
  results.errors = errors
  console.log(JSON.stringify(results))
  process.exitCode = 1
} finally {
  await browser.close()
  writeFileSync(dir + '/guided-board-check.json', JSON.stringify(results, null, 2))
}
