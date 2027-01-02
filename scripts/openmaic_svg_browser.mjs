// Offline native widget protocol rehearsal, no teaching service or student state.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'
import { widget } from './openmaic_widget.mjs'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || '/private/tmp/maic15c4')
mkdirSync(dir, { recursive: true })
const plans = JSON.parse(execFileSync('.venv/bin/python', ['-c',
  'from tests.test_openmaic_svg import previews; import json; print(json.dumps(previews()))']))
const browser = await chromium.launch({ channel: 'chrome' })
try {
  for (const [width, colorScheme] of [[1440, 'light'], [1440, 'dark'], [390, 'light']]) {
    const page = await browser.newPage({ viewport: { width, height: width === 390 ? 600 : 900 },
      colorScheme, reducedMotion: colorScheme === 'dark' ? 'reduce' : 'no-preference' })
    const errors = []
    page.on('pageerror', e => errors.push(String(e)))
    const host = 'http://127.0.0.1:18190/svg-rehearsal'
    await page.route('**/*', route => {
      const request = route.request()
      if (request.url() === host && request.frame() === page.mainFrame() && request.isNavigationRequest()) {
        return route.fulfill({ contentType: 'text/html', body: `<!doctype html>
          <style>body{margin:0;color-scheme:light dark}iframe{border:0;width:100%;height:100vh;display:block}</style>
          <main></main>` })
      }
      errors.push(request.url())
      return route.abort()
    })
    for (const plan of plans) {
      const { planVersion, interactionId } = plan.board
      const html = widget(plan)
      assert.equal(html, plan.scene.content.html)
      const mount = async () => {
        await page.goto(host)
        await page.evaluate(doc => {
          window.__sync = []
          window.addEventListener('message', event => {
            if (event.data?.type === 'VISUAL_SYNC') window.__sync.push(event.data)
          })
          const child = document.createElement('iframe')
          child.setAttribute('sandbox', 'allow-scripts')
          child.srcdoc = doc
          document.querySelector('main').append(child)
        }, html)
        await expect(body).toHaveAttribute('data-progress', '0')
      }
      const frame = page.frameLocator('iframe')
      const body = frame.locator('body')
      const send = message => page.locator('iframe').evaluate((f, data) => f.contentWindow.postMessage(data, '*'), message)
      const reveal = i => send({ type: 'REVEAL_ELEMENT', target: plan.scene.actions[i * 2].target })
      const state = patch => send({ type: 'SET_WIDGET_STATE', state: { planVersion, interactionId, ...patch } })
      const done = n => expect(body).toHaveAttribute('data-progress', String(n), { timeout: 10000 })
      const snapshot = () => frame.locator('#objects').innerHTML()
      await mount()
      const comparison = plan.kp_id === 'seasons'
      async function checkOpening() {
        const visible = frame.locator('#objects g[visibility="visible"]')
        await expect(visible).toHaveCount(2)
        assert.deepEqual(await visible.evaluateAll(nodes => nodes.map(n => [n.dataset.id, getComputedStyle(n).opacity])),
          [['day', '1'], ['night', '1']])
      }
      if (comparison) await checkOpening()
      await reveal(1)
      await expect(body).toHaveAttribute('data-error', 'order')
      await state({ planVersion: 'old', progress: 2 })
      await expect(body).toHaveAttribute('data-error', 'version')
      await done(0)
      await reveal(0)
      if (colorScheme === 'light' && !comparison) {
        await expect(frame.locator('#laser')).toHaveAttribute('visibility', 'visible')
        await state({ command: 'pause' })
        await expect(body).toHaveAttribute('data-paused', 'true')
        const paused = await snapshot()
        await page.waitForTimeout(130)
        assert.equal(await snapshot(), paused)
        await state({ command: 'resume' })
      }
      await done(1)
      await reveal(0)
      await reveal(1)
      await done(2)
      const final = await snapshot()
      await page.screenshot({ path: dir + '/' + plan.kp_id + '-' + width + '-' + colorScheme + '.png' })
      assert(await body.evaluate(b => b.scrollWidth <= innerWidth && b.scrollHeight <= innerHeight))
      await frame.locator('#replay').click()
      await done(2)
      assert.equal(await snapshot(), final)
      await mount()
      await state({ progress: 2 })
      await done(2)
      assert.equal(await snapshot(), final)
      await mount()
      const signal = (seq, command, patch = {}) => state({ sessionId: 'demo', seq, command, ...patch })
      const clock = (seq, speech_index, position) => signal(seq, 'clock', { speech_index, position })
      await clock(1, 0, .4)
      await expect(frame.locator('#caption')).toHaveText(plan.scene.actions[1].text)
      if (comparison) await checkOpening()
      await signal(2, 'interrupt')
      await clock(3, 0, 1)
      await expect(body).toHaveAttribute('data-position', '0.4')
      await signal(4, 'resume')
      await clock(5, 0, 1)
      await done(1)
      await signal(6, 'disconnect')
      await mount()
      await signal(1, 'restore', { progress: 1 })
      await clock(2, 1, 1)
      await clock(2, 1, 1)
      await done(2)
      assert.equal(await snapshot(), final)
      await state({ sessionId: 'demo', seq: 3, rate: 1.5 })
      await expect(body).toHaveAttribute('data-rate', '1.5')
      await expect(frame.locator('#rate')).toHaveText('1.5×')
      await signal(5, 'resume')
      await expect(body).toHaveAttribute('data-error', 'sequence')
      await expect(body).toHaveAttribute('data-paused', 'true')
      await expect(frame.locator('#caption')).toContainText('同步暂停 · ')
      const reports = await page.evaluate(() => window.__sync)
      const fallback = reports.find(report => report.event === 'fallback')
      assert.deepEqual({ reason: fallback.reason, planVersion: fallback.planVersion,
        interactionId: fallback.interactionId, sessionId: fallback.sessionId },
        { reason: 'sequence', planVersion, interactionId, sessionId: 'demo' })
      assert(reports.some(report => report.event === 'confirmed' && report.progress === 2))
      assert(reports.filter(report => report.event === 'fallback').length === 1)
      assert.deepEqual(errors, [])
      console.log(plan.kp_id, width, colorScheme, 'OK')
    }
    await page.close()
  }
} finally {
  await browser.close()
}
