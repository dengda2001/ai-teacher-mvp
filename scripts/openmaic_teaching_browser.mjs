// Real assigned lesson. No synthetic widget events or server state setup.
import assert from 'node:assert/strict'
import { appendFileSync } from 'node:fs'

export async function teachingBrowser(page, room, dir, expect) {
  const shell = page.locator('dialog.teaching')
  const button = name => shell.getByRole('button', { name, exact: true })
  const frame = page.frameLocator('iframe[title=OpenMAIC]')
  const play = frame.locator('[data-toolbar-control="play"]:visible').first()
  const note = shell.locator('.teaching-feedback p')
  const shot = name => page.screenshot({ path: dir + '/teaching-' + name + '.png' })
  const accepted = []
  const capture = async response => {
    const req = response.request()
    if (!response.url().endsWith('/openmaic') || req.method() !== 'POST') return
    const { payload, type, classroom_seq } = req.postDataJSON()
    const state = await response.json().catch(() => null)
    const row = { seq: classroom_seq, type, scene: payload.scene_id, action: payload.action_index,
      source: payload.source, status: response.status(), outcome: state?.outcome?.decision,
      reason: state?.waitState?.waitReason, teacher: state?.branch?.text, reading: state?.branch?.current_a }
    appendFileSync(dir + '/teaching.jsonl', JSON.stringify(row) + '\n')
    console.log(JSON.stringify(row))
    if (state?.outcome?.decision === 'accept' && state.expected_version === room.expected_version) accepted.push(row)
  }
  page.on('response', capture)
  try {
    await expect(shell).toBeVisible()
    await play.waitFor({ timeout: 60000 })
    if (await play.getAttribute('aria-label') !== 'Pause') await play.click()
    await expect.poll(() => accepted.some(row => row.type === 'playback.action_executed'), { timeout: 15000 }).toBe(true)
    await button('暂停').click()
    await expect(shell.getByRole('status')).toHaveText('已暂停')
    await shot('pause')
    await button('继续讲解').click()
    const input = shell.getByLabel('自由回答')
    const board = room.plans.find(p => p.board?.component === 'guided-board')
    const quiz = frame.getByTestId('board-question')
    if (board) {
      let panel
      await expect.poll(async () => {
        for (const f of page.frames()) if (await f.locator('#line-power').isVisible()) {
          panel = f
          return true
        }
        return false
      }, { timeout: 90000 }).toBe(true)
      for (const [line, count] of [['power', 4], ['ohm', 4], ['sub', 5], ['note', 1]]) {
        await expect(panel.locator('#line-' + line + ' .part.revealed')).toHaveCount(count, { timeout: 45000 })
        await shot('board-' + line)
      }
      await expect(quiz).toBeVisible({ timeout: 120000 })
      await expect(quiz.getByRole('button', { name: '确认预测' })).toBeDisabled()
      await expect(input).toHaveCount(0)
    } else {
      await expect(input).toBeVisible({ timeout: 180000 })
      await button('Compare the power readings').click()
      await expect(note).toContainText('first reading')
      await input.fill('I am not sure')
      await button('发送预测').click()
      await expect.poll(() => accepted.some(row => row.source === 'free' && row.reason === 'prediction')).toBe(true)
      await input.fill('Twice as much')
      await expect.poll(() => accepted.some(row => row.source === 'draft')).toBe(true)
    }
    await shot('prediction')
    await page.reload()
    await page.locator('.maic-lesson summary').click()
    await page.getByText('恢复互动课堂', { exact: true }).click()
    if (board) await expect(quiz).toBeVisible({ timeout: 90000 })
    else await expect(input).toHaveValue('Twice as much', { timeout: 90000 })
    const findWidget = async () => {
      for (const f of page.frames()) if (await f.locator('#current-slider').isVisible()) return f
    }
    await expect.poll(async () => !!await findWidget(), { timeout: 30000 }).toBe(true)
    const widget = await findWidget()
    const slider = widget.locator('#current-slider')
    await expect(slider).toBeDisabled()
    const answer = process.env.MAIC_PREDICTION || 'Twice as much'
    if (board) {
      await quiz.getByRole('button', { name: /same/ }).click()
      await quiz.getByRole('button', { name: /2 times/ }).click()
      assert.equal(accepted.filter(r => r.source === 'quick').length, 0)
      await quiz.getByRole('button', { name: '确认预测' }).click()
      await expect(quiz.getByRole('button', { name: /2 times/ })).toBeDisabled()
      await shot('review')
      await quiz.getByRole('button', { name: '继续实验' }).click()
      assert.equal(accepted.filter(r => r.source === 'quick' && r.reason === 'slider').length, 1)
    } else {
      await input.fill(answer)
      await button('发送预测').click()
    }
    await expect(slider).toBeEnabled()
    if (board || answer === 'Twice as much') {
      await expect(note).toContainText('P = VI')
      await expect(widget.locator('#volts')).toHaveAttribute('data-focus', '')
    } else await expect(note).toContainText(/fixed/)
    await shot('feedback')
    await slider.press('ArrowRight')
    await expect(note).toContainText('9 W')
    await expect(note).toContainText('90 J')
    await expect(note).toContainText('2.25')
    await expect(widget.locator('#reference-line')).toBeVisible()
    await shot('midpoint')
    for (const question of ['Will resistance change?', 'What if the metal resistor heats up?']) {
      await button('插话').click()
      await shell.getByLabel('我的问题').fill(question)
      await button('提出问题').click()
      await expect(note).toContainText('real metal')
      await shot('interrupt-' + question.length)
      await button('继续讲解').click()
      await expect(button('继续讲解')).toHaveCount(0)
      await expect(button('暂停')).toBeEnabled()
      await expect(slider).toBeEnabled()
      await expect(slider).toHaveValue('1.5')
    }
    await slider.press('End')
    await expect(note).toContainText('160 J')
    await shot('compare')
    assert.equal(accepted.filter(r => r.source === 'wait').length, 1)
    assert.equal(accepted.filter(r => r.source === 'interrupt').length, 2)
    console.log('Teaching rehearsal passed')
  } finally { page.off('response', capture) }
}
