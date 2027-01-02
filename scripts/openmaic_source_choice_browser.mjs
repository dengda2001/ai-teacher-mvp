import assert from 'node:assert/strict'

// Exercise only visible controls. Use a fresh assignment per choice to avoid resetting a real answer.
export async function sourceChoiceBrowser(page, room, dir, expect) {
  const plan = room.plans.find(p => p.cue_user?.promptVersion === 'source-choice-v1')
  assert(plan, 'missing verified source prediction')
  const quiz = page.frameLocator('iframe[title=OpenMAIC]').getByTestId('board-question')
  const confirm = quiz.getByRole('button', { name: '确认预测' })
  const answer = process.env.MAIC_SOURCE_CHOICE || 'B'
  const target = plan.cue_user.revealTarget
  assert(!('prediction_key' in plan))
  assert((target ? ['A', 'B', 'C', 'D'] : ['B', 'C']).includes(answer))
  const requests = []
  const record = req => {
    if (req.method() !== 'POST' || !req.url().endsWith('/openmaic')) return
    const body = req.postDataJSON()
    if (body.payload.scene_id === plan.scene.id) requests.push(body.payload)
  }
  page.on('request', record)
  try {
    await expect(quiz).toBeVisible({ timeout: 150000 })
    const data = JSON.parse(plan.scene.content.html.match(/id="plan">([\s\S]*?)<\/script>/)[1])
    const next = data.steps.find(step => step.phase === 'reveal')
    const reveal = next.actions.find(a => target ? a.target === target :
      data.objects.some(o => o.id === a.target && o.type === 'formula'))
    assert(reveal, 'prediction is missing a bound reveal')
    let board
    for (const frame of page.frames()) {
      const group = frame.locator('#objects g[data-id="' + reveal.target + '"]')
      if (await group.count()) { board = group; break }
    }
    assert(board, 'answer object is missing from the drawing')
    await expect(board).toHaveAttribute('visibility', 'hidden')
    await expect(confirm).toBeDisabled()
    await expect(quiz.getByRole('status')).toHaveCount(0)
    const option = letter => quiz.getByRole('button').nth('ABCD'.indexOf(letter))
    await option(answer === 'A' ? 'B' : 'A').click()
    await option(answer).click()
    assert.equal(requests.filter(p => p.source === 'quick').length, 0)
    await page.screenshot({ path: dir + '/prediction-' + answer + '.png' })
    await confirm.click()
    if (target) await expect(quiz.getByRole('status')).toHaveText(/\S/)
    else await expect(quiz.getByRole('status')).toContainText(answer === 'C' ? '对了' : '另一段')
    const sent = requests.filter(p => p.source === 'quick')
    assert.equal(sent.length, 1)
    assert.equal(sent[0].text[0], answer)
    await expect(board).toHaveAttribute('visibility', 'hidden')
    await page.screenshot({ path: dir + '/feedback-' + answer + '.png' })
    await quiz.getByRole('button', { name: '继续讲解' }).click()
    await expect(quiz).toBeHidden()
    await expect(board).toHaveAttribute('visibility', 'visible', { timeout: 30000 })
    console.log('Source prediction and explicit continuation OK', answer)
  } finally {
    page.off('request', record)
  }
}
