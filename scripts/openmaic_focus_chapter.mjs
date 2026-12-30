import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { focusBrowser } from './openmaic_focus_browser.mjs'
const dir = 'data/openmaic.local/maic15-focus'
const [runtime] = JSON.parse(readFileSync(dir + '/runtime.json'))
const [course] = JSON.parse(readFileSync(dir + '/preview.json')).courses
const { chromium, expect } = createRequire('/private/tmp/maic15b-native/package.json')('@playwright/test')
const browser = await chromium.launch({ channel: 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' })
  await page.addInitScript(theme => {
    if (location.origin === 'http://127.0.0.1:3101') localStorage.setItem('theme', theme)
  }, process.env.MAIC_THEME || 'light')
  page.on('pageerror', e => console.error(e.message))
  page.on('console', msg => { if (msg.type() === 'error') console.error(msg.text().slice(0, 240)) })
  const url = new URL('http://127.0.0.1:5173/maic-preview.html')
  url.searchParams.set('course', runtime.id)
  url.searchParams.set('scene', runtime.segments[1].runtimeScene)
  console.log(url.href)
  await page.goto(url.href, { waitUntil: 'domcontentloaded' })
  await focusBrowser(page, course, dir, expect, true)
  console.log('Chapter review cue, readings and reset OK')
} finally { await browser.close() }
