// Observe native playback in the assigned classroom. Never inject widget events.
import assert from 'node:assert/strict'
import { appendFileSync } from 'node:fs'

export function delayedText(element) {
  return element.type === 'text' && /<p\s[^>]*(?:data-maic-reveal="cue"|class="[^"]*\bmaic-reveal-cue\b[^"]*")/.test(element.content)
}

export async function inspectSlideOpening(frame, slide, expect) {
  const texts = slide.content.canvas.elements.filter(e => e.type === 'text')
  assert(texts.length, 'Missing text on ' + slide.id)
  const initial = [], pending = []
  const ids = texts.map(e => 'screen-element-' + e.id)
  const boxes = frame.locator(ids.map(id => '[id="' + id + '"]:visible').join(','))
  await expect(frame.locator('[id="' + ids[0] + '"]')).toBeAttached({ timeout: 240000 })
  for (const [index, text] of texts.entries()) {
    const id = ids[index]
    const block = frame.locator('[id="' + id + '"]')
    const cue = slide.actions.findIndex(a => ['spotlight', 'laser'].includes(a.type) && a.elementId === text.id)
    const delayed = delayedText(text)
    if (delayed) assert(cue >= 0, 'Missing reveal cue for ' + id)
    if (delayed && cue > 0) {
      await expect(block).toBeAttached()
      await expect(block).toBeHidden()
      pending.push({ id, block, cue })
    } else {
      await expect(block).toBeVisible()
      initial.push(id)
    }
  }
  return { boxes, pending: pending.sort((a, b) => a.cue - b.cue), initial }
}

export async function slideTextMetrics(boxes) {
  return boxes.evaluateAll(async elements => {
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
}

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
    const { boxes, pending, initial } = await inspectSlideOpening(frame, slide, expect)
    log({ scene: slide.id, visible: initial })
    await shot('slide-' + (index + 1) + '-first')
    if (!index && await play.getAttribute('aria-label') !== 'Pause') await play.click()
    const visible = [...initial]
    for (const { id, block, cue } of pending) {
      await expect(block).toBeVisible({ timeout: 180000 })
      visible.push(id)
      const actual = await boxes.evaluateAll(nodes => nodes.map(node => node.id))
      assert.deepEqual(actual.sort(), [...visible].sort(), 'unexpected slide reveal on ' + slide.id)
      log({ scene: slide.id, cue, visible })
    }
    const metrics = await slideTextMetrics(boxes)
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
