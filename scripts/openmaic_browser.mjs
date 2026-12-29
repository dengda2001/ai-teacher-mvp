// Run after openmaic_runtime.mjs. Touch events are Chromium emulation.
import { createRequire } from 'node:module'
import { readFileSync, appendFileSync } from 'node:fs'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || '/tmp/maic09-results')
const courses = JSON.parse(readFileSync(dir + '/runtime.json'))
const browser = await chromium.launch({ channel: 'chrome', headless: true })

async function check(course, mobile) {
  const label = course.course_id + (mobile ? '-mobile' : '-desktop')
  const viewport = mobile ? { width: 390, height: 844 } : { width: 1440, height: 960 }
  const page = await browser.newPage({ viewport, locale: 'zh-CN', hasTouch: mobile, isMobile: mobile })
  const shot = name => page.screenshot({ path: dir + '/' + label + '-' + name + '.png' })
  const log = data => {
    const line = JSON.stringify({ time: new Date(), label, ...data })
    console.log(line)
    appendFileSync(dir + '/browser.jsonl', line + '\n')
  }
  const tool = name => page.locator('[data-toolbar-control="' + name + '"]:visible').first()
  const play = tool('play')
  const press = locator => mobile ? locator.tap() : locator.click()
  const playing = async () => (await play.getAttribute('aria-label')) === 'Pause'
  const toggle = async active => {
    // On a cold import hydration or progress restoration may consume the first click.
    await expect(async () => {
      if (await playing() !== active) await press(play)
      await expect(play).toHaveAttribute('aria-label', active ? 'Pause' : 'Play', { timeout: 1800 })
    }).toPass({ timeout: 12000, intervals: [450, 900] })
  }
  page.setDefaultTimeout(15000)
  await page.route('**/*', route =>
    new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort())
  try {
    await page.goto('http://127.0.0.1:3091/classroom/' + (mobile ? course.restored : course.id), { waitUntil: 'domcontentloaded', timeout: 120000 })
    await play.waitFor({ timeout: 60000 })
    const number = page.locator('[data-canvas-page-number]').first()
    await number.waitFor({ state: 'attached' })
    await page.waitForTimeout(900) // Let the classroom restore its playback position.
    await toggle(false)
    for (let i = Number(await number.textContent()); i > 1; i--) {
      await press(tool('previous'))
      await expect(number).toHaveText(String(i - 1).padStart(2, '0'))
    }
    await toggle(true)
    await shot('slide')
    await toggle(false)
    await toggle(true)
    await toggle(false)
    log({ playback: 'play-pause-resume-pause', viewport })
    const index = course.segments.findIndex(s => s.type === 'interactive')
    assert(index > 0)
    for (let i = 1; i <= index; i++) {
      await press(tool('next'))
      await expect(page.locator('[data-canvas-page-number]').first()).toHaveText(String(i + 1).padStart(2, '0'))
    }
    let frame
    await expect.poll(() => {
      return Promise.all(page.frames().map(async f => {
        if (f !== page.mainFrame() && await f.locator('#power-display,#arc-length-display').count()) frame = f
      })).then(() => Boolean(frame))
    }, { timeout: 20000 }).toBe(true)
    await page.waitForTimeout(550)
    await toggle(false)
    const slider = frame.locator('input[type=range]').first()
    const result = frame.locator('#power-display,#arc-length-display')
    const before = [await slider.inputValue(), await result.innerText()]
    if (mobile) {
      // Native mobile view scales the whole iframe. Convert its CSS pixels
      // to screen coordinates before sending a genuine browser touch sequence.
      const host = await (await frame.frameElement()).boundingBox()
      const point = await slider.evaluate(el => {
        const box = el.getBoundingClientRect()
        return { x: (box.x + box.width * .8) / innerWidth, y: (box.y + box.height / 2) / innerHeight }
      })
      const x = host.x + host.width * point.x
      const y = host.y + host.height * point.y
      log({ host, x, y })
      await page.touchscreen.tap(x, y)
    } else await slider.press('ArrowRight')
    await expect(slider).not.toHaveValue(before[0])
    await expect(result).not.toHaveText(before[1])
    log({ segment: course.segments[index], before, after: [await slider.inputValue(), await result.innerText()] })
    await shot('input')
    await toggle(true)
    const body = frame.locator('body')
    await expect(body).toHaveAttribute('data-actions', /HIGHLIGHT_ELEMENT/, { timeout: 45000 })
    await shot('highlight')
    await expect(body).toHaveAttribute('data-actions', /SET_WIDGET_STATE.*ANNOTATE_ELEMENT/, { timeout: 45000 })
    await expect(slider).toHaveValue(before[0])
    await expect(frame.locator('output')).toBeVisible()
    await shot('annotation')
    await expect(body).toHaveAttribute('data-actions', /REVEAL_ELEMENT HIGHLIGHT_ELEMENT/, { timeout: 45000 })
    const formula = frame.locator('[id$="-formula"]')
    await expect(formula).toBeVisible()
    await expect(formula).toHaveAttribute('data-effect', 'HIGHLIGHT_ELEMENT')
    const started = Date.now()
    await toggle(false)
    await shot('revealed')
    await expect(frame.locator('[data-effect]')).toHaveCount(0, { timeout: 6500 })
    const elapsed = Date.now() - started
    log({ actions: await body.getAttribute('data-actions'), elapsed })
    assert(elapsed >= 4200 && elapsed < 6500)
    await shot('cleared')
    if (course.segments[index + 1]?.role === 'reading') {
      await press(tool('next'))
      await expect(page.locator('[data-canvas-page-number]').first()).toHaveText(String(index + 2).padStart(2, '0'))
      let reader
      await expect.poll(async () => {
        for (const f of page.frames()) {
          if (f !== page.mainFrame() && await f.locator('main#reading').count()) reader = f
        }
        return Boolean(reader)
      }).toBe(true)
      await toggle(true)
      await expect(reader.locator('main .active').first()).toBeVisible({ timeout: 30000 })
      await toggle(false)
      const images = reader.locator('main img')
      const count = await images.count()
      if (course.course_id === 'maths_circles') {
        assert(count > 0)
        await expect.poll(() => images.evaluateAll(nodes => nodes.every(img => img.naturalWidth > 0))).toBe(true)
        for (const [control, output] of [['#sectorA', '#sectorMetrics'], ['#degRadSlider', '#degRadRadOut']]) {
          const initial = await reader.locator(output).innerText()
          await reader.locator(control).press('ArrowRight')
          await expect(reader.locator(output)).not.toHaveText(initial)
        }
      } else await expect(reader.locator('main')).toContainText('Collisions transfer energy')
      await shot('reading')
      log({ reading: true, images: count })
      await press(tool('previous'))
      await expect(page.locator('[data-canvas-page-number]').first()).toHaveText(String(index + 1).padStart(2, '0'))
    }
    await press(tool('previous'))
    await expect(page.locator('[data-canvas-page-number]').first()).toHaveText(String(index).padStart(2, '0'))
    await toggle(true)
    await shot('replay')
    log({ passed: true })
  } catch (error) {
    await shot('failure').catch(() => {})
    log({ passed: false, error: error.message.slice(0, 500), line: error.stack.split('\n').find(l => l.includes('openmaic_browser')) })
    process.exitCode = 1
  } finally {
    await page.close()
  }
}
try {
  for (const mobile of [false, true]) {
    if (process.env.MAIC_DEVICE && process.env.MAIC_DEVICE !== (mobile ? 'mobile' : 'desktop')) continue
    await Promise.all(courses.filter(c => !process.env.MAIC_COURSE || c.course_id === process.env.MAIC_COURSE).map(course => check(course, mobile)))
  }
} finally {
  await browser.close()
}
