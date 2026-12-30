// Browser check for the MAIC-15C-2A dynamic board preview.
// Run after openmaic_runtime.mjs imported the preview into the 3091 runtime.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || 'data/openmaic.local/maic15-board')
const course = JSON.parse(readFileSync(dir + '/runtime.json'))[0]
const preview = JSON.parse(readFileSync(dir + '/preview.json')).courses[0]
const boardPlan = preview.plans.find(plan => plan.kp_id === 'heat' && plan.role === 'board')
assert(boardPlan, 'board plan missing')
const boardIndex = preview.plans.indexOf(boardPlan) + 1
const origin = 'http://127.0.0.1:3091'
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' })
const errors = []
page.on('pageerror', e => errors.push(String(e.message).slice(0, 200)))
page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
const shot = name => page.screenshot({ path: dir + '/board-' + name + '.png' })
const results = {}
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
  await go(1)
  await shot('intro')
  await go(boardIndex)
  await toggle('Play')
  await page.waitForTimeout(300)
  await shot('initial')
  await toggle('Pause')
  const formulas = ['.katex']
  await expect(page.locator(formulas[0]).first()).toBeVisible({ timeout: 90000 })
  await shot('formula-1')
  await expect(page.locator(formulas[0])).toHaveCount(2, { timeout: 90000 })
  await shot('formula-2')
  await expect(page.locator(formulas[0])).toHaveCount(3, { timeout: 90000 })
  await shot('formula-3')
  await expect(page.getByText('Think first:').first()).toBeVisible({ timeout: 90000 })
  await page.waitForTimeout(800)
  await shot('question')
  await expect(play).toHaveAttribute('aria-label', 'Play', { timeout: 120000 })
  await shot('end')
  const info = await page.evaluate(() => ({
    katex: Array.from(document.querySelectorAll('.katex')).map(el => el.textContent),
    body: document.body.innerText,
  }))
  assert.deepEqual(info.katex, ['P=VI', 'V=IR', 'P=(IR)I=I2R'])
  for (const option of ['A) same', 'B) 2 times', 'C) 4 times', 'D) 8 times']) {
    assert(info.body.includes(option), 'missing option ' + option)
  }
  assert(!/correct answer|the answer is/i.test(info.body), 'answer must not be revealed on the board')
  results.ok = true
  results.widget = { formulas: info.katex, stoppedAtQuestion: true }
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
  writeFileSync(dir + '/board-check.json', JSON.stringify(results, null, 2))
}
