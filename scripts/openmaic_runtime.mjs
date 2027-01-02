// Local rehearsal only. Generate input with python -m scripts.openmaic_preview.
import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
import { createRequire } from 'node:module'
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { widget } from './openmaic_widget.mjs'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const dir = resolve(process.argv[3] || '/tmp/maic09-results')
mkdirSync(dir, { recursive: true, mode: 0o700 })
const JSZip = createRequire(root + '/package.json')('jszip')
const { createRuntimeClient } = await import(root + '/runtime/contract/generated/sdk.ts')
const origin = process.env.MAIC_FOCUS === '1' ? 'http://127.0.0.1:3101' : 'http://127.0.0.1:3091'
const sdk = createRuntimeClient({
  baseUrl: origin + '/api',
  fetch: (url, init) => fetch(url, {
    ...init, redirect: 'error', signal: AbortSignal.timeout(90000),
    headers: { ...init.headers, origin },
  }),
})
const key = () => ({ idempotencyKey: randomUUID() })
async function finish(read) {
  for (let i = 0; i < 120; i++) {
    const job = await read()
    if (job.status === 'succeeded') return job
    if (['failed', 'cancelled'].includes(job.status)) throw Error(job.errorCode || job.status)
    await sleep(500)
  }
  throw Error('Runtime job timeout')
}

async function restore(name, bytes) {
  const { resource: { id } } = await sdk.registerImport({ ...key(), body: { name, bytes: bytes.length } })
  const { upload: { partBytes } } = await sdk.getImportSnapshot({ id })
  assert(partBytes > 0)
  for (let start = 0; start < bytes.length; start += partBytes) {
    await sdk.putImportPart({ id, number: String(1 + start / partBytes), body: bytes.subarray(start, start + partBytes) })
  }
  await sdk.completeImport({ id, ...key() })
  return (await finish(() => sdk.getImportSnapshot({ id }))).courseId
}

async function inspect(id, expected, chapterName) {
  const snapshot = await sdk.getCourseSnapshot({ id })
  assert(snapshot.owned)
  if (chapterName) assert.equal(snapshot.name, chapterName)
  assert.deepEqual(snapshot.scenes.map(s => s.type), expected.map(s => s.type))
  const ids = snapshot.scenes.map(s => s.id)
  const scenes = []
  while (scenes.length < ids.length) {
    const batch = await sdk.getCourseScenes({ id, ids: ids.slice(scenes.length, scenes.length + 10).join(',') })
    assert(batch.scenes.length, 'Runtime returned an empty scene batch')
    scenes.push(...batch.scenes)
  }
  if (chapterName) {
    for (const [i, scene] of scenes.entries()) {
      assert.equal(scene.content.title, expected[i].title)
      if (expected[i].type === 'interactive') {
        const expectedHtml = expected[i].content.html
        const actualHtml = scene.content.content.html
        if (expectedHtml.includes('/vendor/interactive/')) {
          // Runtime inlines hosted interactive libraries on read; keep the authored tail intact.
          assert(actualHtml.startsWith('<!DOCTYPE html>') && actualHtml.endsWith(expectedHtml.slice(-1000)),
            'Interactive HTML changed at page ' + (i + 1))
        } else {
          assert(actualHtml === expectedHtml, 'Interactive HTML changed at page ' + (i + 1))
        }
      }
    }
  }
  assert.deepEqual(scenes.map(s => s.id), ids)
  // Check both native imports. A working speech track alone cannot establish
  // that a derivation stays hidden after rich-text sanitization.
  for (const [i, scene] of expected.entries()) {
    if (scene.type !== 'slide') continue
    const delayed = scene.content.canvas.elements.filter(e =>
      e.type === 'text' && e.content.includes('data-maic-reveal="cue"')).map(e => e.id)
    const imported = scenes[i].content.content.canvas.elements.filter(e =>
      e.type === 'text' && /<p\s[^>]*class="maic-reveal-cue"/.test(e.content)).map(e => e.id)
    assert.deepEqual(imported, delayed, 'Reveal markers changed at page ' + (i + 1))
  }
  const script = scenes.map(s => s.content.actions.map(a => [a.type, a.text, a.target, a.state, a.content]))
  assert.deepEqual(script, expected.map(s => s.actions.map(a => [a.type, a.text, a.target, a.state, a.content])))
  return { ids, digest: createHash('sha256').update(JSON.stringify(script)).digest('hex') }
}

const input = JSON.parse(readFileSync(process.argv[2] || '/tmp/maic09.json'))
const caps = await sdk.getCapabilities()
assert.equal(caps.contractVersion, '0.35.0')
assert.equal(input.contractVersion, caps.contractVersion)
assert.equal(caps.runtimeVersion, '1.7.0')
assert.equal(caps.principal.kind, 'user')
assert.equal(caps.principal.ownerId, 'teacher01')
const results = []
const chapters = input.courses.some(c => c.course_id === 'chem_equilibrium')
if (chapters) {
  assert.deepEqual(input.courses.map(c => c.course_id).sort(), ['chem_equilibrium', 'maths_circles', 'physics_heat'])
  for (const course of input.courses) {
    assert(course.title?.trim() && course.source.revision && course.plans.length)
    course.plans.forEach((plan, i) => {
      assert.equal(plan.source_revision, course.source.revision)
      assert.equal(plan.scene.order, i + 1)
    })
  }
}
for (const course of input.courses) {
  const { course_id, plans } = course
  if (course.rehearsal_only) {
    assert.equal(process.env.MAIC_FOCUS, '1')
    assert(['pending', 'approved'].includes(course.review_status))
    assert(plans.some(p => p.board?.preview_only && p.board?.review === course.review_status && /^[0-9a-f]{64}$/.test(p.board.reviewRevision) &&
      /^[0-9a-f]{64}$/.test(p.board.candidateVersion)))
    assert(['physics_heat', 'maths_circles'].includes(course_id) || /^auto_[0-9a-f]{16}$/.test(course_id))
  } else if (!chapters) assert(['physics_heat', 'maths_circles'].includes(course_id))
  const chapterName = chapters || course.teacher_script ? '[预演] ' + course.title : undefined
  assert.equal(course.status, 'preview')
  const scenes = plans.map(plan => {
    assert.equal(plan.status, 'validated')
    assert.equal(plan.upstream_snapshot, 'de331b9dcccf62d51475637292b091ef61f2c6c3')
    const { type, title, order, content, actions } = plan.scene
    return { type, title, order, actions, content: type === 'interactive' && !['reading', 'practice'].includes(plan.role) ? { ...content, html: widget(plan) } : content }
  })
  const zip = new JSZip()
  const now = Date.now()
  zip.file('manifest.json', JSON.stringify({
    formatVersion: 1, exportedAt: new Date(now).toISOString(), appVersion: caps.runtimeVersion,
    stage: { name: chapterName ?? '[预演] ' + plans[0].title, description: course.source.path, language: 'zh-CN',
      style: 'professional', createdAt: now, updatedAt: now },
    agents: [], scenes, mediaIndex: {},
  }))
  const name = course_id + '.maic.zip'
  const id = await restore(name, await zip.generateAsync({ type: 'nodebuffer' }))
  console.log(course_id, origin + '/classroom/' + id)
  const first = await inspect(id, scenes, chapterName)
  if (course.teacher_script && plans[1]?.cue_user && process.env.MAIC_FOCUS === '1') {
    console.log('Chapter review', 'http://127.0.0.1:5173/maic-preview.html?course=' + id + '&scene=' + first.ids[1])
  }
  const { resource } = await sdk.startExport({ id, ...key(), body: { format: 'course-package' } })
  const job = await finish(() => sdk.getExportSnapshot({ id: resource.id }))
  const bytes = Buffer.from(await (await sdk.getExportContent({ id: job.id })).arrayBuffer())
  assert.equal(bytes.length, job.bytes)
  writeFileSync(dir + '/' + name, bytes, { mode: 0o600 })
  const restored = await restore(name, bytes)
  assert.notEqual(restored, id)
  const second = await inspect(restored, scenes, chapterName)
  assert.equal(first.digest, second.digest)
  results.push({ course_id, chapterName, rehearsal_sha256: course.rehearsal_sha256, source: course.source, id, restored, digest: first.digest,
    segments: plans.map((p, i) => ({ kp: p.kp_id, role: p.role, segment: p.segment_id, scene: p.scene.id,
      runtimeScene: first.ids[i], restoredScene: second.ids[i], type: p.scene.type })) })
}
writeFileSync(dir + '/runtime.json', JSON.stringify(results, null, 2), { mode: 0o600 })
