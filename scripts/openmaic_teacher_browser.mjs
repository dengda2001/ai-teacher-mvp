// Run against a fresh local demo only. Never pass a live teacher token.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { once } from 'node:events'

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01')
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test')
const dir = resolve(process.argv[2] || '/tmp/maic13-results')
mkdirSync(dir, { recursive: true })

async function check(browser, url, width) {
  const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 960 } })
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('dialog', dialog => dialog.accept())
  await expect.poll(async () => {
    try { return (await page.request.get(new URL(url).origin)).status() }
    catch { return 0 }
  }).toBe(200)
  await page.goto(url)
  const find = selector => page.locator(selector)
  await expect(find('#demo')).toBeVisible()
  assert.equal(new URL(page.url()).hash, '')
  const students = find('.student')
  assert(await students.count() >= 2)
  const initial = await find('#progress').innerText()
  await students.last().click()
  await expect(find('.stats strong')).toHaveText('0 / 0')
  for (const type of ['subject', 'course', 'chapter', 'lesson']) {
    await find('.' + type + ' input').first().check()
    await expect(find('#assign')).toBeEnabled()
    await find('#clear').click()
    await expect(find('#assign')).toBeDisabled()
  }
  const boxes = find('.chapter + .lesson input')
  await boxes.first().check()
  await boxes.nth(1).check()
  await expect(find('#assign')).toHaveText('分配 2 项')
  await find('#assign').click()
  await expect(find('.stats strong')).toHaveText('0 / 2')
  await students.first().click()
  await expect(find('#progress')).toHaveText(initial, { useInnerText: true })
  await students.last().click()
  await page.reload()
  await students.last().click()
  await expect(find('.stats strong')).toHaveText('0 / 2')
  await boxes.first().check()
  await expect(find('#revoke')).toHaveText('撤销 1 项')
  await expect(find('#assign')).toBeDisabled()
  const extra = find('.lesson:not(:has(em)) input')
  if (await extra.count()) {
    await extra.first().check()
    await expect(find('#assign')).toHaveText('分配 1 项')
    await expect(find('#revoke')).toHaveText('撤销 1 项')
  }
  await page.evaluate(() => window.scrollTo(0, 0))
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.screenshot({ path: resolve(dir, width + '.png'), fullPage: true })
  await find('#revoke').click()
  await expect(find('.stats strong')).toHaveText('0 / 1')
  await boxes.nth(1).check()
  await find('#revoke').click()
  await expect(find('.stats strong')).toHaveText('0 / 0')
  assert.deepEqual(errors, [])
  await page.close()
  console.log(width, 'OK')
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  for (const width of [1440, 390]) {
    const child = spawn('.venv/bin/python', ['-u', '-m', 'scripts.openmaic_teacher', '--demo', '--port', '0'],
      { stdio: ['ignore', 'pipe', 'inherit'] })
    try {
      const lines = createInterface({ input: child.stdout })
      const [url] = await Promise.race([
        once(lines, 'line', { signal: AbortSignal.timeout(60000) }),
        once(child, 'exit').then(() => { throw new Error('Demo failed to start') }),
      ])
      assert(url.startsWith('http://127.0.0.1:'))
      await check(browser, url, width)
    } finally {
      child.kill()
    }
  }
} finally {
  await browser.close()
}
