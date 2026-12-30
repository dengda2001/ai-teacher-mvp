// Called from the assignment rehearsal, after opening the real student iframe.
import assert from 'node:assert/strict'
import { appendFileSync } from 'node:fs'

export async function focusBrowser(page, room, dir, expect, preview = false) {
  const frame = page.frameLocator('iframe[title=OpenMAIC]')
  const theme = process.env.MAIC_THEME || 'light'
  const tool = name => frame.locator('[data-toolbar-control="' + name + '"]:visible').first()
  const play = tool('play')
  const number = frame.locator('[data-canvas-page-number]').first()
  const log = record => appendFileSync(dir + '/focus.jsonl', JSON.stringify({ theme, at: Date.now(), ...record }) + '\n')
  const shot = async name => {
    log({ name })
    await page.screenshot({ path: dir + '/' + theme + '-' + name + '.png' })
  }
  const studentEvents = []
  const capture = async res => {
    if (!res.url().endsWith('/openmaic') || res.request().method() !== 'POST') return
    const { type, payload, classroom_seq } = res.request().postDataJSON()
    const state = await res.json().catch(() => null)
    log({ type, classroom_seq, action: payload.action_index, source: payload.source, ok: state?.outcome?.decision })
    if (state?.outcome?.decision === 'accept') studentEvents.push({ type, payload, state })
  }
  page.on('response', capture)
  try {
    await play.waitFor({ timeout: 60000 })
    await expect(frame.locator('html')).toHaveClass(theme === 'dark' ? /\bdark\b/ : /^(?!.*\bdark\b)/)
    await page.waitForTimeout(900)
    if (await play.getAttribute('aria-label') === 'Pause') await play.click()
    const at = room.plans.findIndex(p => p.cue_user)
    assert(at >= 0)
    if (!preview) {
      const scene = room.plans[at].scene.id
      assert(!room.cues?.[scene]?.closed, 'Prediction already completed. Prepare a fresh rehearsal directory per theme.')
    }
    const go = async target => {
      const from = Number(await number.textContent())
      assert(Number.isInteger(from) && from > 0)
      const step = Math.sign(target - from)
      for (let i = from; i !== target; i += step) {
        await tool(step > 0 ? 'next' : 'previous').click()
        await expect(number).toHaveText(String(i + step).padStart(2, '0'))
      }
    }
    await go(1)
    await shot('intro')
    await go(at + 1)
    let widget
    await expect.poll(async () => {
      for (const f of page.frames()) if (await f.locator('#current-slider').isVisible()) widget = f
      return !!widget
    }, { timeout: 20000 }).toBe(true)
    const slider = widget.locator('#current-slider')
    await expect(slider).toBeDisabled()
    await shot('normal')
    if (await play.getAttribute('aria-label') !== 'Pause') await play.click()
    await expect(widget.locator('#circuit')).toHaveAttribute('data-effect', 'HIGHLIGHT_ELEMENT', { timeout: 10000 })
    await shot('highlight')
    await expect(widget.locator('#lattice')).toBeVisible({ timeout: 35000 })
    await expect(widget.locator('#circuit')).not.toHaveAttribute('data-effect', 'HIGHLIGHT_ELEMENT')
    await shot('clear')
    const cue = frame.getByTestId('prediction-cue')
    await expect(cue).toBeVisible({ timeout: 65000 })
    await expect(cue.getByRole('group').getByRole('button')).toHaveCount(3)
    await expect(slider).toBeDisabled()
    await expect(play).toHaveAttribute('aria-label', 'Play')
    await cue.getByLabel('自由回答').fill('  My prediction: more heat  ')
    if (!preview) await expect.poll(() => studentEvents.some(e => e.payload.source === 'draft')).toBe(true)
    await shot('paused')
    const source = theme === 'dark' ? 'free' : 'quick'
    await cue.getByText(source === 'free' ? '发送预测' : 'Compare the power readings', { exact: true }).click()
    await expect(cue).toBeHidden()
    if (!preview) {
      await expect.poll(() => studentEvents.some(e => e.payload.source === source)).toBe(true)
      const event = studentEvents.find(e => e.payload.source === source)
      assert(event && event.state.expected_version === room.expected_version)
      const saved = event.state.cues[event.payload.sceneId]
      assert.equal(saved.draft, '  My prediction: more heat  ')
      assert(saved.closed && saved.source === source)
    }
    await expect(slider).toBeEnabled({ timeout: 30000 })
    const reading = async (power, heat) => {
      await expect(widget.locator('#power-display')).toHaveText(power + ' W')
      await expect(widget.locator('#energy-display')).toHaveText(heat + ' J')
      const reference = widget.locator('#reference-line')
      await expect(reference).toBeVisible()
      const geometry = await reference.evaluate(line => {
        const box = line.getBBox()
        return { center: box.x + box.width / 2, bar: Number(document.querySelector('#bar').getAttribute('width')) }
      })
      assert.equal(geometry.center, 150)
      assert.equal(geometry.bar, geometry.center * heat / 40)
      log({ amperes: await slider.inputValue(), power, heat })
    }
    await reading(4, 40)
    await slider.press('ArrowRight')
    await reading(9, 90)
    await shot('midpoint')
    await slider.press('ArrowRight')
    await reading(16, 160)
    await expect(widget.locator('mark')).toHaveText('I²')
    await shot('compare')
    // The native host scales its iframe. Map the button center into page pixels.
    const reset = widget.locator('#reset')
    await expect(reset).toBeVisible()
    const center = await reset.evaluate(button => {
      const box = button.getBoundingClientRect()
      return { x: (box.x + box.width / 2) / innerWidth, y: (box.y + box.height / 2) / innerHeight }
    })
    const host = await (await widget.frameElement()).boundingBox()
    assert(host && center.x > 0 && center.x < 1 && center.y > 0 && center.y < 1)
    await page.mouse.click(host.x + center.x * host.width, host.y + center.y * host.height)
    await reading(4, 40)
    await expect(widget.locator('mark')).toHaveCount(0)
    await shot('reset')
    await slider.press('End')
    await reading(16, 160)
    if (!preview) await expect.poll(() => studentEvents.some(e => e.payload.variables?.current_a === 2)).toBe(true)
  } catch (err) {
    await shot('focus-failure')
    throw err
  } finally {
    page.off('response', capture)
  }
}
