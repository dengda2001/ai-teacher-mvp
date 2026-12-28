// Only against the isolated scripts.openmaic_local rehearsal on loopback.
// No API routes are mocked. Course identity is checked before opening a frame.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { randomUUID } from 'node:crypto'
import { appendFileSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const dir = resolve(process.argv[2] || '/private/tmp/maic-live09')
const runtime = JSON.parse(readFileSync(dir + '/runtime.json'))
const { chromium, expect } = createRequire('/private/tmp/maic09-native/package.json')('@playwright/test')
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const base = 'http://127.0.0.1:5173'
const bff = 'http://127.0.0.1:18109'
const chapters = { physics_heat: 'ch23-heating-effect-of-an-electric-current', maths_circles: 'maths-circles' }
async function check(course, mobile) {
  const viewport = mobile ? { width: 390, height: 844 } : { width: 1440, height: 960 }
  const page = await browser.newPage({ viewport, hasTouch: mobile, isMobile: mobile, locale: 'zh-CN' })
  page.setDefaultTimeout(20000)
  const label = course.course_id + (mobile ? '-mobile' : '-desktop')
  const log = details => {
    const line = JSON.stringify({ label, time: new Date(), ...details })
    console.log(line)
    appendFileSync(dir + '/live.jsonl', line + '\n')
  }
  const shot = name => page.screenshot({ path: dir + '/' + label + '-' + name + '.png' })
  const button = name => page.getByRole('button', { name, exact: true })
  const open = async () => {
    const summary = page.locator('.maic-lesson summary')
    if (!await page.locator('.maic-lesson[open]').count()) await summary.click()
  }
  const request = async (path, data) => {
    const res = data ? await page.request.post(bff + path, { data, headers: { origin: base } }) : await page.request.get(bff + path)
    assert(res.ok(), path + ' ' + res.status())
    return res
  }
  const received = []
  page.on('response', async res => {
    if (!res.url().endsWith('/openmaic') || res.request().method() !== 'POST') return
    const { type, payload, classroom_seq } = res.request().postDataJSON()
    const ok = res.ok() && (await res.json().catch(() => null))?.outcome?.decision === 'accept'
    log({ type, classroom_seq, scene: payload.scene_id, action: payload.action_index, ok })
    if (ok) received.push({ type, payload })
  })
  page.on('pageerror', error => console.error(label, error.message.slice(0, 120)))
  await page.route('**/*', route => {
    const target = new URL(route.request().url())
    if (target.origin === base && target.pathname.startsWith('/api/')) {
      return route.continue({ url: bff + target.pathname + target.search })
    }
    return [base, 'http://127.0.0.1:3091'].includes(target.origin) ? route.continue() : route.abort()
  })
  try {
    const me = await (await request('/api/auth/dev-login', {})).json()
    const lesson = await (await request('/api/lessons', { chapter_id: chapters[course.course_id] })).json()
    const path = '/api/lessons/' + lesson.lesson_id
    if (!lesson.snapshot.prompt) {
      await request(path + '/turn', { action: {
        type: 'start', action_id: randomUUID(), expected_version: lesson.snapshot.version,
      } })
    }
    const room = async () => (await request(path + '/openmaic')).json()
    const initial = await room()
    assert.equal(initial.runtime_course_id, course.id)
    assert.equal(initial.gate.locked, false)
    await page.addInitScript(([key, id]) => localStorage.setItem(key, id),
      ['ait:lesson:' + me.student_id, lesson.lesson_id])
    await page.goto(base + '/?mock=0&maic=local')
    await open()
    const select = page.getByLabel('回看讲稿')
    const first = initial.plans[0]
    if (await select.inputValue() !== first.scene.id) await select.selectOption(first.scene.id)
    await expect(select).toHaveValue(first.scene.id)
    const enter = async () => {
      await button('进入互动课堂').click()
      await expect(button('返回讲稿')).toBeEnabled({ timeout: 100000 })
    }
    await enter()
    const frame = page.frameLocator('iframe[title=OpenMAIC]')
    const tool = name => frame.locator('[data-toolbar-control="' + name + '"]:visible').first()
    const play = tool('play')
    await play.click()
    await expect.poll(() => received.some(e => e.type === 'playback.action_executed' &&
      e.payload.action_type === 'speech' && e.payload.action_index > 1), { timeout: 15000 }).toBe(true)
    if (await play.getAttribute('aria-label') === 'Pause') await play.click()
    await shot('playback')
    await button('返回讲稿').click()
    const saved = (await room()).restore.payload
    assert.equal(saved.paused_reason, 'native')
    assert.equal(saved.scene_id, first.scene.id)
    assert.equal(first.scene.actions[saved.action_index].type, 'speech')
    await open()
    await button('插话').click()
    for (let i = 0; i < 2; i++) {
      await page.getByLabel('记录你的追问').fill('这一段的变量有什么关系？')
      await button('记录发言').click()
      await page.getByLabel('回答本轮追问').fill('固定一个量再比较。')
      await button('记录发言').click()
      await page.getByLabel('记录你的追问').waitFor()
    }
    await button('结束讨论，返回讲稿').click()
    await button('插话').waitFor()
    await page.reload()
    await open()
    await enter()
    const restored = (await room()).restore.payload
    assert.equal(restored.scene_id, saved.scene_id)
    assert.equal(restored.action_index, saved.action_index)
    assert.equal(restored.paused_reason, 'native')
    await shot('restore')
    const interactive = initial.plans.findIndex(p => p.scene.type === 'interactive')
    for (let i = 1; i <= interactive; i++) {
      await tool('next').click()
      await expect(frame.locator('[data-canvas-page-number]').first()).toHaveText(String(i + 1).padStart(2, '0'))
    }
    let widget
    await expect.poll(async () => {
      for (const f of page.frames()) {
        if (await f.locator('#power-display,#arc-length-display').count()) widget = f
      }
      return !!widget
    }).toBe(true)
    const slider = widget.locator('input[type=range]').first()
    const before = await slider.inputValue()
    if (mobile) {
      const host = await (await widget.frameElement()).boundingBox()
      const [x,y] = await slider.evaluate(el => {
        const box = el.getBoundingClientRect()
        return [(box.x + box.width * .8) / innerWidth, (box.y + box.height / 2) / innerHeight]
      })
      await page.touchscreen.tap(host.x + host.width * x, host.y + host.height * y)
    } else await slider.press('ArrowRight')
    await expect(slider).not.toHaveValue(before)
    await expect.poll(() => received.some(e => e.type === 'interaction.widget_changed' &&
      e.payload.scene_id === initial.plans[interactive].scene.id)).toBe(true)
    await shot('widget')
    await button('返回讲稿').click()
    const final = await room()
    assert.equal(final.expected_version, initial.expected_version)
    assert.equal(final.current_scene_id, initial.plans[interactive].scene.id)
    log({ passed: true, saved, restored, final: final.current_scene_id })
  } catch (error) {
    await shot('failure').catch(() => {})
    log({ passed: false, reason: error.message.slice(0, 450), line: error.stack.split('\n').find(l => l.includes('openmaic_live_browser')) })
    process.exitCode = 1
  } finally {
    await page.close()
  }
}
try {
  for (const mobile of [false, true]) {
    if (process.env.MAIC_DEVICE && process.env.MAIC_DEVICE !== (mobile ? 'mobile' : 'desktop')) continue
    for (const course of runtime) {
      if (!process.env.MAIC_COURSE || process.env.MAIC_COURSE === course.course_id) await check(course, mobile)
    }
  }
} finally {
  await browser.close()
}
