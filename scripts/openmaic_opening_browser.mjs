// Read-only input: clone the local course databases (including WAL changes)
// before login. No teacher service, reassignment, answers or progress on 18109.
import assert from 'node:assert/strict'
import { spawn, execFileSync } from 'node:child_process'
import { mkdtempSync, realpathSync, readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { tmpdir } from 'node:os'
import { delayedText, inspectSlideOpening, slideTextMetrics } from './openmaic_sector_browser.mjs'

const source = realpathSync(process.argv[2])
assert([realpathSync(tmpdir()), realpathSync('/tmp')].includes(dirname(source)))
const config = JSON.parse(readFileSync(source + '/courses.json'))
assert.equal(config.evidence, 'isolated rehearsal only; no production acceptance')
assert.equal(config.db, source + '/courses.sqlite')
const dir = mkdtempSync('/private/tmp/maic-opening-')
console.log('Opening evidence', dir)
execFileSync('.venv/bin/python', ['-c', `
import json, pathlib, sqlite3, sys, shutil
src, dst = map(pathlib.Path, sys.argv[1:])
for name in ('teaching.sqlite', 'authoring.sqlite', 'courses.sqlite'):
    assert not (src / name).is_symlink()
    db = sqlite3.connect((src / name).as_uri() + '?mode=ro', uri=True)
    db.backup(sqlite3.connect(dst / name))
    db.close()
for name in ('preview.json', 'runtime.json', 'pending.json'):
    if (src / name).exists():
        shutil.copyfile(src / name, dst / name)
config = json.loads((src / 'courses.json').read_text())
config['db'] = str(dst / 'courses.sqlite')
(dst / 'courses.json').write_text(json.dumps(config))
`, source, dir])
const root = resolve(process.env.MAIC_ROOT || '/private/tmp/maic15b-native')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const service = spawn('.venv/bin/python', ['-u', '-m', 'scripts.openmaic_local', 'serve',
  '--directory', dir, '--port', '0'], { stdio: ['ignore', 'inherit', 'pipe'] })
const timer = setTimeout(() => service.kill(), 60000)
let browser, page
try {
  let bff
  const lines = createInterface({ input: service.stderr })
  for await (const line of lines) {
    console.log(line)
    bff = line.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/)?.[1]
    if (bff) break
  }
  assert(bff)
  clearTimeout(timer)
  service.stderr.resume()
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  const base = 'http://127.0.0.1:5173'
  await page.route(url => url.origin === base && url.pathname.startsWith('/__board/'), route => {
    const url = new URL(route.request().url())
    return route.continue({ url: bff + url.pathname.slice('/__board'.length) + url.search })
  })
  await page.goto(base + '/?mock=0&maic=local&focus=1&teaching=1&board=1')
  await page.getByRole('button', { name: '开发登录' }).click()
  const entry = page.locator('.my-courses .assigned-kp').filter({ hasText: '圆与扇形' })
  const opened = page.waitForResponse(res => res.url().endsWith('/openmaic') && res.ok())
  await entry.getByRole('button').click()
  const room = await (await opened).json()
  const illustrated = process.env.MAIC_ILLUSTRATED === '1'
  const delayed = process.env.MAIC_DELAYED === '1'
  const first = illustrated || delayed ? room.plans.find(({ scene }) =>
    scene.type === 'slide' &&
    (!illustrated || scene.content.canvas.elements.some(el => el.type === 'image')) &&
    (!delayed || scene.content.canvas.elements.some(delayedText)))?.scene : room.plans[0].scene
  assert(first, 'No slide matches the requested checks')
  const select = page.getByLabel('回看讲稿')
  await expect(select).toBeVisible({ timeout: 20000 })
  if (illustrated || delayed) await select.selectOption(first.id)
  await expect(select).toHaveValue(first.id)
  await page.getByRole('button', { name: '进入互动课堂', exact: true }).click()
  const frame = page.frameLocator('iframe[title=OpenMAIC]')
  const play = frame.locator('button[data-toolbar-control="play"]:visible').first()
  await expect(play).toHaveAccessibleName('Play', { timeout: 60000 })
  await expect(play).toBeEnabled()
  await expect(play).toHaveCSS('background-color', 'rgb(7, 89, 133)')
  const hint = frame.locator('.cursor-pointer > .w-20.h-20.rounded-full:has(svg.lucide-play)')
  await expect(hint).toBeHidden()
  const { initial, boxes, pending } = await inspectSlideOpening(frame, first, expect)
  assert(initial.length)
  if (illustrated) {
    const image = first.content.canvas.elements.find(el => el.type === 'image')
    const rendered = frame.locator('[id="screen-element-' + image.id + '"] img')
    await expect.poll(() => rendered.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true)
  }
  const metrics = await slideTextMetrics(boxes)
  assert.deepEqual(metrics.filter(m => !m.lines || m.excess > 2), [])
  await page.screenshot({ path: dir + '/opening.png' })
  await play.click()
  await expect(play).toHaveAccessibleName('Pause')
  if (delayed) {
    assert(pending.length, 'Expected at least one hidden derivation before playback')
    for (const [step, { block }] of pending.entries()) {
      await expect(block).toBeVisible({ timeout: 120000 })
      await expect(boxes).toHaveCount(initial.length + step + 1)
    }
    const revealed = await slideTextMetrics(boxes)
    assert.deepEqual(revealed.filter(m => !m.lines || m.excess > 2), [])
    console.log('Delayed slide revealed', first.id, revealed)
    await page.screenshot({ path: dir + '/revealed.png' })
  }
  await play.click()
  await expect(play).toHaveAccessibleName('Play')
  await expect(hint).toBeHidden()
  await page.screenshot({ path: dir + '/paused.png' })
  console.log('Maths opening, toolbar play and pause OK', { initial, metrics })
} catch (error) {
  await page?.screenshot({ path: dir + '/failure.png' }).catch(() => {})
  throw error
} finally {
  clearTimeout(timer)
  // Disconnect the classroom before asking Uvicorn to drain its open requests.
  try {
    await browser?.close()
  } finally {
    if (service.exitCode === null && service.signalCode === null) {
      const closed = new Promise(resolve => service.once('close', resolve))
      service.kill()
      const stop = setTimeout(() => service.kill('SIGKILL'), 10000)
      await closed
      clearTimeout(stop)
    }
  }
}
