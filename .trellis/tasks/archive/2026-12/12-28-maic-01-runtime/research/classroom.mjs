import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const root = resolve(process.env.MAIC_ROOT || '/tmp/maic01');
const { chromium, expect } = createRequire(root + '/package.json')('@playwright/test');
const { ids } = JSON.parse(readFileSync(root + '/baseline.json'));
const origin = 'http://127.0.0.1:3091';
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' });
const tool = name => page.locator('[data-toolbar-control="' + name + '"]:visible').first();
const play = tool('play');
const shot = name => page.screenshot({ path: root + '/' + name + '.png' });
const state = name => expect(play).toHaveAttribute('aria-label', name, { timeout: 10000 });
page.setDefaultTimeout(15000);
await page.route('**/*', route => {
  const { hostname } = new URL(route.request().url());
  return hostname === '127.0.0.1' || hostname === 'localhost' || hostname.endsWith('.localhost')
    ? route.continue() : route.abort();
});
page.on('response', r => {
  const path = new URL(r.url()).pathname;
  if (path.includes('classroom-chats') || r.status() >= 400) {
    console.log('http', r.status(), path.replace(/\/[^/]{16,}/g, '/…'));
  }
});
try {
  const health = await page.request.get(origin + '/api/v1/capabilities');
  assert.equal((await health.json()).principal.ownerId, 'teacher01');
  await page.goto(origin + '/classroom/' + ids[1], { waitUntil: 'domcontentloaded', timeout: 120000 });
  await play.waitFor({ timeout: 60000 });
  await expect(page.getByTestId('scene-item')).toHaveCount(3);
  await shot('entry');
  if (await play.getAttribute('aria-label') === 'Play') await play.click();
  await state('Pause');
  await shot('playing');
  await page.keyboard.press('t');
  const input = page.locator('textarea:visible').last();
  await input.waitFor();
  await state('Play');
  await shot('interrupt');
  await page.keyboard.press('Escape');
  await input.waitFor({ state: 'hidden' });
  await play.click();
  await state('Pause');
  await play.click();
  await state('Play');
  console.log('play, input pause, cancel, resume, pause');
  const stage = page.locator('[data-playback-stage]');
  await tool('whiteboard').click();
  await expect(stage).toHaveAttribute('data-whiteboard', 'true');
  await shot('whiteboard');
  await tool('whiteboard').click();
  await expect(stage).toHaveAttribute('data-whiteboard', 'false');
  console.log('whiteboard open/close');
  await tool('next').click();
  const pageNumber = page.locator('[data-canvas-page-number]:visible').first();
  await expect(pageNumber).toHaveText('02');
  let slider;
  await expect.poll(async () => {
    for (const frame of page.frames()) {
      if (frame === page.mainFrame()) continue;
      const candidate = frame.locator('input[type=range]:visible').first();
      if (await candidate.count()) {
        slider = candidate;
        return true;
      }
    }
    return false;
  }, { timeout: 30000 }).toBe(true);
  const before = await slider.inputValue();
  await slider.press('ArrowRight');
  await expect(slider).not.toHaveValue(before);
  console.log('interactive', before, await slider.inputValue());
  await shot('interactive');
  await tool('previous').click();
  await expect(pageNumber).toHaveText('01');
  if (await play.getAttribute('aria-label') === 'Play') await play.click();
  await state('Pause');
  await shot('replay');
  console.log('returned to first scene, playing');
  await page.keyboard.press('t');
  await input.fill('请用白板再解释一下弧长公式。');
  await input.press('Enter');
  await page.waitForTimeout(6000);
  await shot('question');
  console.log('question submitted, UI notices', (await page.locator('[role=alert], [data-sonner-toast]').allTextContents()).map(s => s.slice(0, 100)));
} catch (error) {
  await shot('failure');
  console.error(error.message.slice(0, 800), error.stack.split('\n').filter(s => s.includes('classroom.mjs:')));
  process.exitCode = 1;
} finally {
  await browser.close();
}
