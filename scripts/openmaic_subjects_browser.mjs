// Widget reuse checks only. No student session or publishing.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { widget } from './openmaic_widget.mjs'
const { chromium, expect } = createRequire('/private/tmp/maic15b-native/package.json')('@playwright/test')
const { courses } = JSON.parse(readFileSync('data/openmaic.local/maic15/preview.json'))
const math = courses.find(c => c.course_id === 'maths_circles').plans.find(p => p.role === 'simulation')
const chem = courses.find(c => c.course_id === 'chem_equilibrium')
const target = chem.cues.equilibrium
const reading = chem.plans.find(p => p.kp_id === 'equilibrium' && p.role === 'reading')
const dir = process.argv[2]
const browser = await chromium.launch({ channel: 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1080, height: 700 } })
  await page.route('**/*', route => route.abort())
  const mount = async plan => {
    await page.setContent('<iframe sandbox="allow-scripts" style="width:980px;height:630px"></iframe>')
    await page.locator('iframe').evaluate((el, html) => { el.srcdoc = html }, widget(plan))
    return page.frameLocator('iframe')
  }
  const m = await mount(math)
  const radius = m.locator('#radius-slider')
  const angle = m.locator('#angle-slider')
  const area = m.locator('#sector-area-display')
  for (const [r, a] of [[4,180],[4,90],[8,90]]) {
    for (const [el, value] of [[radius,r],[angle,a]]) await el.fill(String(value))
    await expect(area).toHaveText((Math.PI*r*r*a/360).toFixed(2))
    await expect(m.locator('#sector-arc')).toHaveAttribute('d', /^M110 /)
    await page.screenshot({ path: dir + '/sector-' + r + '-' + a + '.png' })
  }
  const quote = await page.evaluate(({html,target}) => new DOMParser().parseFromString(html,'text/html')
    .querySelector(target)?.textContent, { html: reading.scene.content.html, target })
  assert(quote?.includes('forward and reverse reactions continue at equal rates'))
  const c = await mount({ scene: { content: { html: readFileSync('scripts/openmaic_equilibrium.html','utf8') } },
    evidence: { action: { targets:['#time','#rates','#particles'], variables:[{ name:'progress' }] } },
    playback_policy: { effect_auto_clear_ms:5000 } })
  await expect(c.locator('#particles')).toBeHidden()
  await c.locator('#time').press('End')
  await expect(c.locator('#particles')).toBeVisible()
  await expect(c.locator('#observation')).toContainText('can differ')
  await expect(c.locator('animate')).toHaveCount(2)
  await page.screenshot({ path: dir + '/equilibrium.png' })
  console.log('Sector and equilibrium widget checks passed', target)
} finally { await browser.close() }
