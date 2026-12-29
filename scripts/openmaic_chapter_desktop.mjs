// Local preview only. Run after openmaic_runtime.mjs with the same output directory.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const JSZip = createRequire(root + '/package.json')('jszip')
const dir = resolve(process.argv[2] || 'data/openmaic.local/maic15')
const { courses } = JSON.parse(readFileSync(dir + '/preview.json'))
const runtime = JSON.parse(readFileSync(dir + '/runtime.json'))
const samples = {
  physics_heat: ['ch23_heating_effect_of_an_electric_current.html', 'heat'],
  maths_circles: ['Maths/3. length_area_volume.html', 'circles'],
  chem_equilibrium: ['Chem/chemical_equilibrium.html', 'equilibrium'],
}
for (const records of [courses, runtime]) {
  assert.deepEqual(records.map(c => c.course_id).sort(), Object.keys(samples).sort())
}
assert.equal(new Set(runtime.flatMap(c => [c.id, c.restored])).size, 6)
const viewport = { width: 1440, height: 960 }
const origin = 'http://127.0.0.1:3091'
const browser = await chromium.launch({ channel: 'chrome' })
async function check(course) {
  const { course_id, plans } = course
  const [path, kp] = samples[course_id]
  const mapping = runtime.find(c => c.course_id === course_id)
  assert.equal(course.source.path, path)
  assert.deepEqual(mapping.source, course.source)
  assert.equal(mapping.rehearsal_sha256, course.rehearsal_sha256)
  assert.equal(mapping.chapterName, '[预演] ' + course.title)
  assert.deepEqual(mapping.segments.map(s => s.scene), plans.map(p => p.scene.id))
  const index = plans.findIndex(p => p.kp_id === kp && p.role === 'reading')
  assert(index > 0)
  const { title, actions } = plans[index].scene
  const cue = actions.findIndex(a => a.type === 'widget_highlight' && /^#cue\d+$/.test(a.target))
  assert(cue > 0 && actions[cue + 1].type === 'speech')
  // The teacher's generated prompt can paraphrase or ask about the highlighted source.
  assert(actions[cue + 1].text.trim())
  // Native export can reorder widget state keys. Compare values structurally,
  // then hash in native order to check the exact digest recorded on import.
  const zip = await JSZip.loadAsync(readFileSync(dir + '/' + course_id + '.maic.zip'))
  const manifest = JSON.parse(await zip.file('manifest.json').async('string'))
  assert.equal(manifest.stage.name, mapping.chapterName)
  const project = scene => scene.actions.map(a => [a.type, a.text, a.target, a.state, a.content])
  const script = manifest.scenes.map(project)
  assert.deepEqual(script, plans.map(p => project(p.scene)))
  assert.equal(createHash('sha256').update(JSON.stringify(script)).digest('hex'), mapping.digest)
  const page = await browser.newPage({ viewport, locale: 'zh-CN' })
  const shot = label => page.screenshot({ path: dir + '/' + course_id + '-desktop-' + label + '.png' })
  const tool = name => page.locator('[data-toolbar-control="' + name + '"]:visible').first()
  const play = tool('play')
  const heading = page.locator('header h1:visible, [data-testid="workbench-fullscreen-title"]:visible').first()
  const number = page.locator('[data-canvas-page-number]').first()
  const toggle = async label => {
    await expect(async () => {
      if (await play.getAttribute('aria-label') !== label) await play.click()
      await expect(play).toHaveAttribute('aria-label', label, { timeout: 1800 })
    }).toPass({ timeout: 12000 })
  }
  page.setDefaultTimeout(15000)
  try {
    const quote = await page.evaluate(({ html, target }) => {
      const source = new DOMParser().parseFromString(html, 'text/html')
      return source.querySelector('main#reading ' + target)?.textContent
    }, { html: plans[index].scene.content.html, target: actions[cue].target })
    assert(quote?.trim(), 'Missing reading source at ' + actions[cue].target)
    await page.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
    await page.goto(origin + '/classroom/' + mapping.id, { waitUntil: 'domcontentloaded', timeout: 120000 })
    await play.waitFor({ timeout: 60000 })
    await number.waitFor({ state: 'attached' })
    await page.waitForTimeout(900) // Native progress restoration.
    await toggle('Play')
    const go = async target => {
      const from = Number(await number.textContent())
      assert(Number.isInteger(from) && from >= 1 && from <= plans.length)
      const step = Math.sign(target - from)
      for (let i = from; i !== target; i += step) {
        await tool(step > 0 ? 'next' : 'previous').click()
        await expect(number).toHaveText(String(i + step).padStart(2, '0'))
      }
    }
    await go(1)
    await expect(heading).toHaveText(plans[0].scene.title)
    const header = page.getByTestId('classroom-full-header')
    if (await header.isVisible()) await expect(header).toContainText(mapping.chapterName)
    await toggle('Pause')
    await shot('intro')
    await toggle('Play')
    await go(index + 1)
    await expect(heading).toHaveText(title)
    let reader
    await expect.poll(async () => {
      for (const frame of page.frames()) {
        if (frame !== page.mainFrame() && await frame.locator('main#reading ' + actions[cue].target).isVisible()) {
          reader = frame
          return true
        }
      }
      return false
    }, { timeout: 20000 }).toBe(true)
    const node = reader.locator(actions[cue].target)
    await expect(node).toHaveText(quote)
    await toggle('Pause')
    await expect(node).toHaveClass(/\bactive\b/, { timeout: 45000 })
    await expect(node).toBeInViewport()
    await shot('highlight')
    await toggle('Play')
    const size = reader.locator('#size')
    const main = reader.locator('#reading')
    const before = await main.evaluate(el => getComputedStyle(el).fontSize)
    await size.press('ArrowRight')
    await expect(main).not.toHaveCSS('font-size', before)
    await shot('reading')
    return { course_id, kp, title, page: index + 1, target: actions[cue].target, passed: true }
  } catch (error) {
    await shot('failure').catch(() => {})
    throw error
  } finally {
    await page.close()
  }
}
const results = []
try {
  for (const course of courses) {
    try {
      results.push(await check(course))
      console.log(course.course_id, 'desktop OK')
    } catch (error) {
      console.error(course.course_id, error)
      results.push({ course_id: course.course_id, passed: false })
      process.exitCode = 1
    }
  }
} finally {
  await browser.close()
  writeFileSync(dir + '/desktop.json', JSON.stringify({ viewport, results }, null, 2), { mode: 0o600 })
}
