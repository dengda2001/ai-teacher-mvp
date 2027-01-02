// Real assigned lesson: exercises the source-bound drawing scene through the native player.
// No synthetic widget events or server state setup; host controls come from the visible buttons.
import assert from 'node:assert/strict'
import { appendFileSync } from 'node:fs'

export async function visualSyncBrowser(page, room, roomUrl, dir, expect, course) {
  const shell = page.locator('dialog.teaching')
  const button = name => shell.getByRole('button', { name, exact: true })
  const select = page.getByLabel('回看讲稿')
  const plan = room.plans.find(p => p.board?.component === 'visual-plan')
  assert(plan, course + ' missing visual-plan scene')
  const data = JSON.parse(plan.scene.content.html.match(
    /<script type="application\/json" id="plan">([\s\S]*?)<\/script>/)[1])
  const captions = data.captions
  const generated = Boolean(plan.board.candidateVersion)
  if (generated) {
    assert.match(plan.board.candidateVersion, /^[0-9a-f]{64}$/)
    assert.equal(plan.board.review, 'pending')
    assert.equal(plan.board.preview_only, true)
    assert.equal(plan.board.publishable, false)
    assert.equal(plan.board.sourceFingerprint.sha256, plan.board.source_sha)
    assert.deepEqual(plan.scene.actions.filter(a => a.type === 'speech').map(a => a.text), captions)
    assert(captions.length >= 2)
  } else assert.equal(captions.length, 3)
  assert.deepEqual(data.timeline.map(t => t.speech_index), captions.map((_, i) => i))
  assert(data.timeline.every(t => Number.isInteger(t.duration_ms) && t.duration_ms >= 2000))
  const expectedActions = data.steps.flatMap(step => step.actions.map(action => action.type))
  for (const caption of captions) assert.doesNotMatch(caption, /160\s*j|4\s*times|四倍|quadruple/i)
  const log = row => appendFileSync(dir + '/visual-' + course + '.jsonl', JSON.stringify(row) + '\n')
  const reports = []
  const api = []
  const onConsole = async msg => {
    if (msg.type() !== 'info' || !msg.text().startsWith('MAIC visual')) return
    const value = await msg.args()[1].jsonValue().catch(() => null)
    if (!value) return
    reports.push(value)
    log({ report: value })
  }
  const onResponse = async response => {
    const request = response.request()
    if (!response.url().endsWith('/openmaic') || request.method() !== 'POST') return
    const body = request.postDataJSON()
    const state = await response.json().catch(() => null)
    const row = { seq: body.classroom_seq, type: body.type, scene: body.payload?.scene_id,
      action: body.payload?.action_index, source: body.payload?.source,
      outcome: state?.outcome?.decision, reason: state?.waitState?.waitReason,
      status: response.status() }
    api.push(row)
    log(row)
  }
  page.on('console', onConsole)
  page.on('response', onResponse)
  const findWidget = async () => {
    for (const frame of page.frames()) {
      if (await frame.locator('#caption').count() && await frame.locator('#objects').count()) return frame
    }
  }
  const openLesson = async () => {
    if (!await page.locator('.maic-lesson[open]').count()) await page.locator('.maic-lesson summary').click()
  }
  const shot = name => page.screenshot({ path: dir + '/visual-' + course + '-' + name + '.png' })
  try {
    await openLesson()
    // Start from the original first scene so playback reaches the drawing by native scene advance.
    const first = room.plans[0].scene.id
    if (await select.inputValue() !== first) await select.selectOption(first)
    await expect(select).toHaveValue(first)
    await page.getByRole('button', { name: '进入互动课堂', exact: true }).click()
    await expect(shell).toBeVisible()
    const player = page.frameLocator('iframe[title=OpenMAIC]')
    const play = player.locator('[data-toolbar-control="play"]:visible').first()
    const speed = player.locator('[data-toolbar-control="speed"]:visible').first()
    await play.waitFor({ timeout: 60000 })
    await expect.poll(async () => await play.getAttribute('aria-label'), { timeout: 15000 }).toBe('Play')
    const opening = room.plans[0].scene
    const pendingBlocks = []
    if (generated && opening.type === 'slide') {
      const firstSpeech = opening.actions.findIndex(a => a.type === 'speech')
      for (const element of opening.content.canvas.elements.filter(e => e.type === 'text')) {
        const cue = opening.actions.findIndex(a => ['spotlight', 'laser'].includes(a.type) && a.elementId === element.id)
        const block = player.locator('[id="screen-element-' + element.id + '"]')
        await expect(block).toBeAttached()
        if (cue > firstSpeech) {
          await expect(block).toBeHidden()
          pendingBlocks.push({ cue, block })
        } else await expect(block).toBeVisible()
      }
      await shot('opening')
    }
    await play.click()
    for (const { block } of pendingBlocks.sort((a, b) => a.cue - b.cue)) {
      await expect(block).toBeVisible({ timeout: 60000 })
    }
    let widget
    await expect.poll(async () => !!(widget = await findWidget()), { timeout: 180000 }).toBe(true)
    const body = () => widget.locator('body')
    await expect(body()).toHaveAttribute('data-progress', '0')
    await expect(widget.locator('#caption')).toHaveText(captions[0])
    await expect(body()).toHaveAttribute('data-speech-index', '0')
    if (generated) {
      await expect(widget.locator('#caption')).toBeHidden()
      const theme = await player.locator('html').evaluate(root => root.classList.contains('dark') ? 'dark' : 'light')
      await expect(widget.locator('html')).toHaveAttribute('data-theme', theme)
      log({ theme, candidateVersion: plan.board.candidateVersion, reviewRevision: plan.board.reviewRevision,
        planVersion: plan.board.planVersion, captions: captions.length })
      const original = widget.locator('#original img')
      if (plan.board.sourceFingerprint.asset_sha256) {
        await expect.poll(() => original.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true)
      } else await expect(original).toHaveCount(0)
    }
    await shot('step-1')
    await expect(body()).toHaveAttribute('data-progress', '1', { timeout: 30000 })
    await expect(widget.locator('#caption')).toHaveText(captions[1])
    await expect(body()).toHaveAttribute('data-speech-index', '1')

    // Pause holds the drawing and caption at the current fraction of the step.
    await button('暂停').click()
    await expect(shell.getByRole('status')).toHaveText('已暂停', { timeout: 15000 })
    await expect(body()).toHaveAttribute('data-paused', 'true')
    const held = await body().evaluate(node => ({
      progress: node.dataset.progress, position: node.dataset.position,
      caption: document.getElementById('caption').textContent }))
    const heldHtml = await widget.locator('#objects').innerHTML()
    await page.waitForTimeout(700)
    assert.deepEqual(await body().evaluate(node => ({
      progress: node.dataset.progress, position: node.dataset.position,
      caption: document.getElementById('caption').textContent })), held)
    assert.equal(await widget.locator('#objects').innerHTML(), heldHtml)
    await expect.poll(() => api.some(row => row.type === 'interaction.branch' &&
      row.source === 'pause' && row.reason === 'pause' && row.outcome === 'accept')).toBe(true)
    await shot('pause')
    await button('继续讲解').click()
    await expect(shell.getByRole('status')).not.toHaveText('已暂停')
    await expect(body()).toHaveAttribute('data-paused', 'false')

    // The player's own speed control is the only rate source in the hosted session.
    await expect(widget.locator('#rate')).toBeDisabled()
    await speed.click()
    await expect(body()).toHaveAttribute('data-rate', '1.25')
    await expect(widget.locator('#rate')).toHaveText('1.25×')
    await speed.click()
    await expect(body()).toHaveAttribute('data-rate', '1.5')
    await speed.click()
    await expect(body()).toHaveAttribute('data-rate', '2')
    await speed.click()
    await expect(body()).toHaveAttribute('data-rate', '1')

    // Student interruption pauses the drawing until the teacher's reply is closed.
    await button('插话').click()
    await expect(body()).toHaveAttribute('data-paused', 'true')
    await shell.getByLabel('我的问题').fill('这一条边为什么这样画？')
    await button('提出问题').click()
    await expect.poll(() => api.some(row => row.type === 'interaction.branch' && row.source === 'interrupt' &&
      row.outcome === 'accept' && row.reason === 'interrupt'), { timeout: 15000 }).toBe(true)
    await expect(shell.locator('.teaching-feedback p')).toContainText(/discussion/i)
    await expect(body()).toHaveAttribute('data-paused', 'true')
    const beforeInterrupt = await body().evaluate(node => ({
      progress: node.dataset.progress, caption: document.getElementById('caption').textContent }))
    await page.waitForTimeout(500)
    await shot('interrupt')
    assert.deepEqual(await body().evaluate(node => ({
      progress: node.dataset.progress, caption: document.getElementById('caption').textContent })), beforeInterrupt)
    await button('继续讲解').click()
    await expect(body()).toHaveAttribute('data-paused', 'false')

    // Reload and resume from the saved anchor without replaying confirmed steps.
    await expect(button('暂停')).toBeEnabled({ timeout: 10000 })
    const pendingPause = page.waitForResponse(response => {
      const req = response.request()
      if (req.method() !== 'POST' || new URL(response.url()).pathname !== new URL(roomUrl).pathname) return false
      const event = req.postDataJSON()
      return event.type === 'interaction.branch' && event.payload.source === 'pause'
    }, { timeout: 15000 })
    const [pauseResponse] = await Promise.all([pendingPause, button('暂停').click()])
    const paused = await pauseResponse.json()
    assert.equal(paused.outcome?.decision, 'accept')
    assert.equal(paused.last_classroom_seq, pauseResponse.request().postDataJSON().classroom_seq)
    await expect(body()).toHaveAttribute('data-paused', 'true')
    // The local hold precedes the serialized breakpoint and branch writes.
    await expect(shell.getByRole('status')).toHaveText('已暂停', { timeout: 15000 })
    const saved = await (await page.request.get(roomUrl)).json()
    assert.equal(saved.last_classroom_seq, paused.last_classroom_seq)
    assert.equal(saved.waitState?.resumeToken, paused.waitState?.resumeToken)
    assert.equal(saved.waitState?.waitReason, 'pause')
    assert.equal(saved.current_scene_id, plan.scene.id)
    const index = saved.waitState.action_index
    const expected = plan.scene.actions.slice(0, index + (index ? 1 : 0))
      .filter(action => action.type === 'widget_reveal').length
    assert(expected >= 1 && expected <= captions.length, 'unexpected anchor ' + expected)
    const beforeReload = reports.length
    await page.reload()
    await openLesson()
    await page.getByRole('button', { name: '恢复互动课堂', exact: true }).click()
    await expect(shell).toBeVisible()
    widget = undefined
    await expect.poll(async () => !!(widget = await findWidget()), { timeout: 90000 }).toBe(true)
    await expect(body()).toHaveAttribute('data-progress', String(expected), { timeout: 30000 })
    await expect(body()).toHaveAttribute('data-paused', 'true')
    await expect(widget.locator('#caption')).toHaveText(captions[expected - 1])
    // The widget paints before postMessage reaches the player, shell and async console reader.
    // Require the actual receipt from the new bridge, never a buffered pre-reload report.
    const bridge = new URL(await page.locator('iframe[title=OpenMAIC]').getAttribute('src'), page.url())
      .searchParams.get('bridge')
    assert(bridge && !reports.slice(0, beforeReload).some(report => report.sessionId === bridge))
    const received = (event, progress) => reports.slice(beforeReload).some(report =>
      report.sessionId === bridge && report.planVersion === data.planVersion &&
      report.interactionId === data.interactionId && report.event === event && report.progress === progress)
    await expect.poll(() => received('restore', expected), { timeout: 15000 }).toBe(true)
    await expect.poll(() => api.some(row => row.seq === saved.last_classroom_seq + 1 &&
      row.source === 'refresh' && row.outcome === 'accept' && row.reason === 'pause')).toBe(true)
    const resumedReports = reports.slice(beforeReload)
    assert(resumedReports.some(report => report.event === 'restore' && report.progress === expected))
    assert(!resumedReports.some(report => report.event === 'confirmed' && report.progress <= expected))
    await shot('restore')
    await button('继续讲解').click()
    if (process.env.MAIC_SOURCE_CHOICE && course === 'maths_circles') {
      assert.equal(plan.cue_user?.promptVersion, 'source-choice-v1')
    }
    if (plan.cue_user?.promptVersion === 'source-choice-v1' && !room.branch?.completed) {
      const { sourceChoiceBrowser } = await import('./openmaic_source_choice_browser.mjs')
      await sourceChoiceBrowser(page, room, dir, expect)
    }
    await expect(body()).toHaveAttribute('data-progress', String(captions.length), { timeout: 30000 * captions.length })
    await expect(widget.locator('#caption')).toHaveText(captions.at(-1))
    await expect(body()).toHaveAttribute('data-paused', 'false')
    await shot('step-' + captions.length)
    if (expected < captions.length) {
      await expect.poll(() => received('confirmed', captions.length), { timeout: 15000 }).toBe(true)
    }
    const confirmed = reports.filter(report => report.event === 'confirmed').map(report => report.progress)
    assert(!api.some(row => row.outcome === 'reject'), 'classroom rejected an event')
    assert.equal(new Set(confirmed).size, confirmed.length, 'confirmed steps repeated: ' + confirmed)
    assert(confirmed.every(value => value > 0 && value <= captions.length))
    const afterRestore = reports.slice(beforeReload).filter(report => report.event === 'confirmed')
    assert(afterRestore.every(report => report.progress > expected))
    const actions = reports.filter(report => report.event === 'action')
    assert(actions.length > 0)
    let cursor = 0
    for (const report of actions) {
      const at = expectedActions.indexOf(report.reason, cursor)
      assert(at >= 0, 'unexpected action ' + report.reason + ' after ' + cursor)
      cursor = at + 1
    }
    if (generated) {
      assert(!reports.some(report => report.event === 'fallback'))
      assert.deepEqual((await widget.locator('#objects g[data-id]').evaluateAll(groups =>
        groups.map(group => group.dataset.id))).sort(), data.objects.map(o => o.id).sort())
    } else {
      const labels = await widget.locator('#objects g[data-id^="label"] text').allTextContents()
      assert.equal(labels.length, 3)
      assert((await widget.locator('#objects g[visibility="visible"]').count()) >= 6)
    }
    assert(api.every(row => !['formal.answer_submitted', 'gate.submitted', 'interaction.cue_user'].includes(row.type)))
    console.log(course, 'visual sync OK', { expected, confirmed, actions: actions.length })
  } finally {
    page.off('console', onConsole)
    page.off('response', onResponse)
  }
  await button('返回讲稿').click()
  await expect(shell).toHaveCount(0)
  await openLesson()
  // Leave the lesson at the original first scene for the native follow-up checks.
  const first = room.plans[0].scene.id
  if (await select.inputValue() !== first) await select.selectOption(first)
  await expect(select).toHaveValue(first)
}
