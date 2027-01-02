// Observe native playback in the assigned classroom. Never inject widget events.
import assert from 'node:assert/strict'
import { appendFileSync } from 'node:fs'

export async function sectorBrowser(page, room, dir, expect) {
  const frame = page.frameLocator('iframe[title=OpenMAIC]')
  const play = frame.locator('[data-toolbar-control="play"]:visible').first()
  const shot = name => page.screenshot({ path: dir + '/sector-' + name + '.png' })
  const start = Date.now()
  const log = row => appendFileSync(dir + '/sector.jsonl', JSON.stringify({
    ms: Date.now() - start, version: room.expected_version, ...row,
  }) + '\n')
  const overflow = []
  // MAIC-15C-6 inserts a source-bound drawing between the first two slides; it is checked separately.
  const plans = room.plans.filter(plan => plan.board?.component !== 'visual-plan')
  async function inspectSlide(index) {
    const slide = plans[index].scene
    const textIds = slide.content.canvas.elements.filter(e => e.type === 'text').map(e => e.id)
    const ordered = [...new Set(slide.actions.filter(a => ['spotlight', 'laser'].includes(a.type))
      .map(a => a.elementId).filter(id => textIds.includes(id)))]
    assert.deepEqual([...ordered].sort(), [...textIds].sort(), 'each text block needs a native cue')
    const ids = ordered.map(id => 'screen-element-' + id)
    assert(ids.length, 'Missing slide text on page ' + (index + 1))
    const boxes = frame.locator(ids.map(id => '[id="' + id + '"]:visible').join(','))
    for (let step = 0; step < ids.length; step++) {
      await expect(frame.locator('[id="' + ids[step] + '"]')).toBeVisible({ timeout: step ? 45000 : 240000 })
      const visible = await boxes.evaluateAll(nodes => nodes.map(node => node.id))
      assert.deepEqual(visible.sort(), ids.slice(0, step + 1).sort(), 'unexpected slide reveal on ' + slide.id)
      log({ scene: slide.id, step, visible })
      if (!step) {
        await shot('slide-' + (index + 1) + '-first')
        if (!index && await play.getAttribute('aria-label') !== 'Pause') await play.click()
      }
    }
    await expect(boxes).toHaveCount(ids.length)
    const metrics = await boxes.evaluateAll(async elements => {
      await document.fonts.ready
      return elements.map(el => {
        const box = el.getBoundingClientRect()
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
        const range = document.createRange()
        let excess = 0, lines = 0
        while (walker.nextNode()) {
          if (!walker.currentNode.textContent.trim()) continue
          range.selectNodeContents(walker.currentNode)
          for (const rect of range.getClientRects()) {
            if (!rect.width || !rect.height) continue
            lines++
            excess = Math.max(excess, box.left - rect.left, rect.right - box.right,
              box.top - rect.top, rect.bottom - box.bottom)
          }
        }
        return { id: el.id, lines, excess }
      })
    })
    log({ page: index + 1, scene: slide.id, metrics })
    await shot('slide-' + (index + 1))
    overflow.push(...metrics.filter(m => !m.lines || m.excess > 2))
  }
  try {
    await play.waitFor({ timeout: 60000 })
    await inspectSlide(0)
    if (!room.branch?.completed && Object.values(room.cues ?? {}).some(cue => cue.promptVersion === 'source-choice-v1')) {
      const { sourceChoiceBrowser } = await import('./openmaic_source_choice_browser.mjs')
      await sourceChoiceBrowser(page, room, dir, expect)
    }
    await inspectSlide(1)
    let widget
    await expect.poll(async () => {
      for (const candidate of page.frames()) {
        if (await candidate.locator('#board-source img').isVisible()) {
          widget = candidate
          return true
        }
      }
      return false
    }, { timeout: 180000 }).toBe(true)
    await expect.poll(() => widget.locator('#board-source img').evaluate(img =>
      img.complete && img.naturalWidth > 0 && img.src.startsWith('data:image/svg+xml;base64,'))).toBe(true)
    const parts = ['turn-0', 'turn-1', 'arc-0', 'arc-1', 'arc-2', 'area-0', 'area-1', 'area-2']
    let last = 0
    const deadline = Date.now() + 150000
    while (last < parts.length && Date.now() < deadline) {
      const state = await widget.evaluate(() => ({
        visible: [...document.querySelectorAll('.part.revealed')].map(p => p.id.slice(5)),
        markers: [...document.querySelectorAll('#board-source i')].flatMap((m, i) => m.hidden ? [] : [i]),
        hidden: [...document.querySelectorAll('.part:not(.revealed)')].every(p =>
          p.getAttribute('aria-hidden') === 'true' && getComputedStyle(p).opacity === '0'),
        laser: !document.querySelector('#laser').hidden,
      }))
      const count = state.visible.length
      if (count !== last) {
        log(state)
        assert.equal(count, last + 1)
        assert.deepEqual(state.visible, parts.slice(0, count))
        assert.deepEqual(state.markers, [count - 1])
        assert(state.hidden && state.laser)
        last = count
        await page.waitForTimeout(580)
        await shot(parts[count - 1])
      }
      await page.waitForTimeout(110)
    }
    assert.equal(last, parts.length)
    for (let i = 2; i < plans.length; i++) {
      if (plans[i].scene.type === 'slide') await inspectSlide(i)
    }
    assert.deepEqual(overflow, [], 'Missing or overflowing slide text: ' + JSON.stringify(overflow))
    console.log('Sector source and eight ordered reveals OK')
  } catch (error) {
    await shot('failure')
    throw error
  }
}
