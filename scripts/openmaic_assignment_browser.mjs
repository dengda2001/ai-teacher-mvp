// Isolated local rehearsal only. Both HTTP services use the same temporary course DB.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync, realpathSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { tmpdir } from 'node:os'

const teaching = process.env.MAIC_TEACHING === '1'
const focus = process.env.MAIC_FOCUS === '1'
const dir = realpathSync(process.argv[2])
assert([realpathSync(tmpdir()), realpathSync('/tmp')].includes(dirname(dir)))
const runtime = JSON.parse(readFileSync(dir + '/runtime.json'))
const config = JSON.parse(readFileSync(dir + '/courses.json'))
assert.equal(dirname(realpathSync(config.db)), dir)
assert.equal(config.evidence, 'isolated rehearsal only; no production acceptance')
assert(config.students['2'])
const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const base = 'http://127.0.0.1:5173'
const children = []
let student
function launch(module, ...args) {
  const child = spawn('.venv/bin/python', ['-u', '-m', 'scripts.openmaic_' + module, ...args],
    { stdio: ['ignore', 'pipe', 'pipe'] })
  children.push(child)
  return child
}
async function start() {
  const service = launch('local', 'serve', '--directory', dir, '--port', '0')
  const lines = createInterface({ input: service.stderr })
  const timer = setTimeout(() => service.kill(), 60000)
  try {
    for await (const line of lines) {
      const match = line.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/)
      if (match) {
        service.stderr.resume()
        return match[1]
      }
      console.log(line)
    }
    throw new Error('Local student server failed to start')
  } finally {
    clearTimeout(timer)
  }
}

try {
  const bff = await start()
  const service = launch('teacher', '--config', dir + '/courses.json', '--port', '0')
  service.stderr.pipe(process.stderr)
  const [url] = await Promise.race([
    once(createInterface({ input: service.stdout }), 'line', { signal: AbortSignal.timeout(30000) }),
    once(service, 'exit').then(() => { throw new Error('Teacher service failed to start') }),
  ])
  assert(url.startsWith('http://127.0.0.1:'))
  const viewport = { width: 1440, height: 960 }
  const teacher = await browser.newPage({ viewport })
  student = await browser.newPage({ viewport })
  teacher.on('dialog', dialog => dialog.accept())
  const errors = []
  for (const page of [teacher, student]) {
    page.setDefaultTimeout(20000)
    page.on('pageerror', e => { errors.push(e.message); console.error(e.message) })
  }
  await expect.poll(async () => {
    try { return (await teacher.request.get(new URL(url).origin)).status() }
    catch { return 0 }
  }).toBe(200)
  await teacher.goto(url)
  await teacher.locator('.student').filter({ has: teacher.getByText('2', { exact: true }) }).click()
  const login = await student.request.post(bff + '/api/auth/dev-login', { data: {}, headers: { origin: base } })
  assert(login.ok())
  assert.equal(String((await login.json()).student_id), '2')
  if (focus) {
    student.on('console', msg => {
      if (msg.type() === 'error') console.error('browser:', msg.text().slice(0, 240))
    })
    student.on('requestfailed', request => console.error('failed', new URL(request.url()).pathname, request.failure()))
  }
  student.on('response', response => {
    const path = new URL(response.url()).pathname
    if (path.startsWith('/api/') || !response.ok()) console.log(response.status(), path)
  })
  // Match only the BFF root. Vite also serves application modules under /src/api/.
  await student.route(url => url.origin === base && url.pathname.startsWith('/api/'), route => {
    const target = new URL(route.request().url())
    return route.continue({ url: bff + target.pathname + target.search })
  })
  if (focus) await student.addInitScript(theme => {
    if (location.origin === 'http://127.0.0.1:3101') localStorage.setItem('theme', theme)
  }, process.env.MAIC_THEME || 'light')
  await student.goto(base + '/?mock=0&maic=local' + (focus ? '&focus=1' : '') + (teaching ? '&teaching=1' : ''))
  const list = student.locator('.my-courses')
  const rows = list.locator('.assigned-kp')
  const refresh = () => list.getByRole('button', { name: '刷新课程' }).click()
  const shot = name => student.screenshot({ path: dir + '/' + name + '.png' })
  const select = async () => {
    for (const box of await teacher.locator('.subject input').all()) await box.check()
  }
  await expect(list).toBeVisible()
  if (await rows.count()) {
    await select()
    await teacher.locator('#revoke').click()
    await expect(teacher.locator('#message')).toHaveText('已撤销分配')
    await refresh()
  }
  await expect(list).toContainText('老师暂时没有分配知识点')
  await select()
  await teacher.locator('#assign').click()
  await expect(teacher.locator('#message')).toHaveText('分配成功')
  await refresh()
  const catalog = await (await student.request.get(bff + '/api/my-courses')).json()
  assert(catalog.available)
  await expect(rows).toHaveCount(catalog.assignments.length)
  const courses = catalog.assignments.filter(row => row.chapter_id)
  assert.equal(courses.length, 2)
  await shot('student-assigned')
  const ordered = focus ? [...catalog.assignments].sort((a,b) =>
    Number(b.course === 'physics_heat') - Number(a.course === 'physics_heat')) : catalog.assignments
  const mathsOnly = process.env.MAIC_MATH_ONLY === '1'
  for (const row of ordered) {
    if (mathsOnly && row.course !== 'maths_circles') continue
    const entry = rows.filter({ hasText: row.title })
    if (!row.chapter_id) {
      await entry.getByText('查看讲义').click()
      await expect(entry.locator('.course-reading')).toBeVisible()
      await entry.getByText('收起讲义').click()
      continue
    }
    const opened = student.waitForResponse(res => res.url().endsWith('/api/lessons') && res.request().method() === 'POST')
    await entry.getByRole('button').click()
    const response = await opened
    assert.equal(response.request().postDataJSON().chapter_id, row.chapter_id)
    const { course, revision, chapter, kp } = row
    assert.deepEqual(response.request().postDataJSON().assignment, { course, revision, chapter, kp })
    const lesson = await response.json()
    assert.equal(lesson.snapshot.chapter.id, row.chapter_id)
    const summary = student.locator('.maic-lesson summary')
    const roomUrl = bff + '/api/lessons/' + lesson.lesson_id + '/openmaic'
    await summary.waitFor().catch(async error => {
      const res = await student.request.get(roomUrl)
      console.error('OpenMAIC summary missing', row.course, res.status(), (await res.json().catch(() => null))?.available)
      throw error
    })
    if (row.course === 'maths_circles') {
      await expect(student.locator('.formula-card')).toHaveCount(0)
    }
    const roomResponse = await student.request.get(roomUrl)
    assert(roomResponse.ok(), 'GET openmaic failed: ' + roomResponse.status())
    const room = await roomResponse.json()
    assert(room.available, 'GET openmaic unavailable for ' + row.course + ': inspect source anchors and rollout status')
    const expected = runtime.find(c => c.course_id === row.course)
    assert(expected)
    assert.equal(room.runtime_course_id, expected.id)
    if (!await student.locator('.maic-lesson[open]').count()) await summary.click()
    await shot('student-' + expected.course_id)
    if (teaching && room.plans.some(p => p.board?.component === 'visual-plan')) {
      const { visualSyncBrowser } = await import('./openmaic_visual_sync_browser.mjs')
      await visualSyncBrowser(student, room, roomUrl, dir, expect, expected.course_id)
    }
    if (process.env.MAIC_NATIVE === '1') {
      const enter = student.getByRole('button', { name: '进入互动课堂', exact: true })
      await expect(async () => {
        if (await student.locator('.maic-lesson:not([open]) summary').count()) await summary.click({ timeout: 1500 })
        await expect(enter).toBeVisible({ timeout: 1000 })
        await enter.click({ timeout: 1500 })
      }).toPass({ timeout: 20000 })
      const back = student.getByText('返回讲稿', { exact: true })
      await expect(back).toBeEnabled({ timeout: 100000 })
      await shot('student-native-' + expected.course_id)
      if (teaching && row.course === 'physics_heat') {
        const { teachingBrowser } = await import('./openmaic_teaching_browser.mjs')
        // The initial /turn can have finished between opening the summary and mounting the player.
        const mounted = await (await student.request.get(roomUrl)).json()
        assert.equal(mounted.runtime_course_id, expected.id)
        assert.equal(mounted.binding.lesson_id, lesson.lesson_id)
        await teachingBrowser(student, mounted, dir, expect)
      } else if (teaching && row.course === 'maths_circles' && room.plans.some(p => p.board)) {
        const { sectorBrowser } = await import('./openmaic_sector_browser.mjs')
        const mounted = await (await student.request.get(roomUrl)).json()
        assert.equal(mounted.runtime_course_id, expected.id)
        assert.equal(mounted.binding.lesson_id, lesson.lesson_id)
        await sectorBrowser(student, mounted, dir, expect)
      } else if (focus && row.course === 'physics_heat') {
        const { focusBrowser } = await import('./openmaic_focus_browser.mjs')
        await focusBrowser(student, room, dir, expect)
      }
      await back.click()
    }
    await student.getByRole('button', { name: '选章', exact: true }).click()
    await expect(rows).toHaveCount(catalog.assignments.length)
  }
  await select()
  await teacher.locator('#revoke').click()
  await expect(teacher.locator('#message')).toHaveText('已撤销分配')
  const denied = student.waitForResponse(res => res.url().endsWith('/api/lessons') && res.request().method() === 'POST')
  await rows.first().getByRole('button').click()
  assert.equal((await denied).status(), 403)
  await expect(list).toContainText('老师暂时没有分配知识点')
  await expect(rows).toHaveCount(0)
  await shot('student-revoked')
  assert.deepEqual(errors, [])
  console.log(mathsOnly ? 'Maths classroom and revocation OK' : 'Teacher assignment, student classroom mapping and revocation OK')
} catch (error) {
  console.error(error)
  if (student) {
    await student.screenshot({ path: dir + '/student-failure.png' }).catch(() => {})
    console.error((await student.locator('body').innerText().catch(() => '')).slice(0, 350))
  }
  throw error
} finally {
  for (const child of children) child.kill()
  await browser.close()
}
