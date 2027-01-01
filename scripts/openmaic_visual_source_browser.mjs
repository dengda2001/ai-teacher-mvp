// Rehearse only the generated reviewer document. No classroom or remote requests.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium } = createRequire(root + '/package.json')('@playwright/test')
const dirs = process.argv.slice(2)
assert.ok(dirs.length)
const browser = await chromium.launch({ channel: 'chrome' })
try {
  for (const dir of dirs) {
    const [course] = JSON.parse(readFileSync(resolve(dir, 'preview.json'))).courses
    const plans = course.plans.filter(p => p.board?.audience === 'teacher_review_only')
    assert.equal(plans.length, 1)
    const plan = plans[0]
    assert.equal(plan.board.publishable, false)
    for (const width of [1440, 390]) {
      const page = await browser.newPage({ viewport: { width, height: width === 390 ? 600 : 900 } })
      const errors = []
      page.on('pageerror', e => errors.push(String(e)))
      const host = 'http://127.0.0.1:18190/source-review'
      await page.route('**/*', route => {
        if (route.request().url() === host && route.request().isNavigationRequest()) {
          return route.fulfill({ contentType: 'text/html', body: plan.scene.content.html })
        }
        errors.push(route.request().url())
        return route.abort()
      })
      await page.goto(host)
      const ratio = await page.locator('svg image').evaluate(async node => {
        const img = new Image()
        img.src = node.href.baseVal
        await img.decode()
        const box = node.getBoundingClientRect()
        if (!(img.naturalWidth && img.naturalHeight && box.height && box.width)) throw Error('empty image')
        return box.width / box.height
      })
      assert.ok(Math.abs(ratio - plan.board.sourceFingerprint.aspect) < 0.001)
      await page.screenshot({ path: resolve(dir, 'review-' + width + '.png') })
      assert.deepEqual(errors, [])
      await page.close()
      console.log(plan.kp_id, width, 'decoded and aspect checked')
    }
  }
} finally {
  await browser.close()
}
