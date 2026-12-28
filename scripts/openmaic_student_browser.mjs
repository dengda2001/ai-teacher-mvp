// Component acceptance with intercepted HTTP fixtures. No live publication or grading.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[3] || '/tmp/maic09-results')
mkdirSync(dir, { recursive: true })
const { courses } = JSON.parse(readFileSync(process.argv[2] || '/tmp/maic09.json'))
const snapshots = readFileSync('frontend/src/mocks/fixtures/03-practice-submit-feedback.jsonl', 'utf8')
  .trim().split('\n').map(line => JSON.parse(line).snapshot).filter(Boolean)
const explain = snapshots.find(s => s.prompt.kind === 'continue')
const practice = snapshots.find(s => s.prompt.stage === 'practice' && s.prompt.kind === 'question')
assert(explain && practice)
const browser = await chromium.launch({ channel: 'chrome', headless: true })

async function check({ course_id, plans }, width) {
  const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 960 } })
  const base = process.env.MAIC_FRONTEND || 'http://127.0.0.1:5173'
  const student_id = 'maic-student-fixture'
  const lesson_id = explain.lesson_id
  const room = {
    available: true, expected_version: explain.version, current_scene_id: plans[0].scene.id,
    binding: { student_id, lesson_id, course_id, course_version: 1, tenant_id: 'fixture', plan_version_id: 1 },
    plans, restore: null, gate: { locked: false }, conversation: null, last_classroom_seq: 0,
  }
  const calls = []
  await page.addInitScript(([key, lesson]) => localStorage.setItem(key, lesson), ['ait:lesson:' + student_id, lesson_id])
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const reply = json => route.fulfill({ json })
    if (path === '/api/me') return reply({ student_id, display_name: '课堂验收' })
    if (path.endsWith('/state')) return reply(room.gate.locked ? practice : explain)
    if (!path.endsWith('/openmaic')) return route.abort()
    if (request.method() === 'POST') {
      const event = request.postDataJSON()
      calls.push(event.type)
      assert.deepEqual(event.binding, room.binding)
      assert.equal(event.classroom_seq, ++room.last_classroom_seq)
      assert.equal(event.expected_version, room.expected_version)
      if (event.type === 'playback.breakpoint_saved') {
        room.restore = { payload: event.payload }
        room.current_scene_id = event.payload.scene_id
      } else if (['discussion.skip', 'discussion.end'].includes(event.type)) {
        room.conversation = null
      } else {
        room.conversation = { mode: event.type.split('.')[0], responder_id: student_id, awaiting_answer: event.type === 'follow_up.ask' }
      }
    }
    return reply(room)
  })
  const label = 'fixture-' + course_id + '-' + width
  const shot = name => page.screenshot({ path: dir + '/' + label + '-' + name + '.png' })
  const button = name => page.getByRole('button', { name, exact: true })
  const transcript = page.locator('.maic-lesson p')
  try {
    await page.goto(base + '/?mock=0')
    await page.locator('.maic-lesson summary').click()
    const first = await transcript.innerText()
    await button('下一句').click()
    await expect(transcript).not.toHaveText(first)
    const checkpoint = await transcript.innerText()
    await button('自由讨论').click()
    await button('跳过讨论').click()
    await button('插话').click()
    for (let i = 0; i < 2; i++) {
      await page.getByLabel('记录你的追问').fill('如何理解这个关系？')
      await button('记录发言').click()
      await page.getByLabel('回答本轮追问').fill('我想先试着代入数值。')
      await button('记录发言').click()
      await page.getByLabel('记录你的追问').waitFor()
    }
    await shot('discussion')
    await button('结束讨论，返回讲稿').click()
    await button('下一句').waitFor()
    await expect(transcript).toHaveText(checkpoint)
    await page.reload()
    await page.locator('.maic-lesson summary').click()
    await expect(transcript).toHaveText(checkpoint)
    await shot('restore')
    room.gate.locked = true
    room.expected_version = practice.version
    await page.reload()
    await expect(page.locator('.maic-note')).toContainText('必答题')
    await expect(page.locator('.maic-lesson')).toHaveCount(0)
    await shot('gate')
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false)
    console.log(new Date().toISOString(), label, calls)
  } catch (error) {
    await shot('failure')
    throw error
  } finally {
    await page.close()
  }
}
try {
  for (const width of [1440, 390]) for (const course of courses) await check(course, width)
} finally {
  await browser.close()
}
