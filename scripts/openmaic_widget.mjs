// Serialized into the two self-contained course packages. No parent API access.
function receiveActions({ controls, targets, duration }) {
  for (const [name, selector] of controls) {
    const input = document.querySelector(selector)
    input.addEventListener('change', event => {
      if (event.isTrusted) parent.postMessage({ kind: 'teacher-widget-input', name, value: +input.value }, '*')
    })
  }
  const timers = new WeakMap()
  const note = document.querySelector('output')
  const mark = (node, kind) => {
    clearTimeout(timers.get(node))
    node.dataset.effect = kind
    timers.set(node, setTimeout(() => {
      delete node.dataset.effect
      if (node === note) node.textContent = ''
    }, duration))
  }
  window.addEventListener('message', ({ source, data }) => {
    if (source !== parent || !data) return
    const { type, target, state, content } = data
    if (type === 'SET_WIDGET_STATE') {
      for (const [name, selector] of controls) {
        const input = document.querySelector(selector)
        const value = state?.[name]
        if (!input.matches(':active') && Number.isFinite(value) && value >= +input.min && value <= +input.max) {
          input.value = String(value)
          input.dispatchEvent(new Event('input'))
        }
      }
    } else {
      if (!targets.includes(target)) return
      const node = document.querySelector(target)
      if (type === 'REVEAL_ELEMENT') node.hidden = false
      else if (type === 'HIGHLIGHT_ELEMENT') mark(node, type)
      else if (type === 'ANNOTATE_ELEMENT') {
        note.textContent = content
        mark(note, type)
        mark(node, type)
      } else return
    }
    document.body.dataset.actions = (document.body.dataset.actions || '') + type + ' '
  })
}

function sector() {
  const angle = document.querySelector('#angle-slider')
  const radius = document.querySelector('#radius-slider')
  const draw = () => {
    const theta = +angle.value * Math.PI / 180
    const r = +radius.value * 10
    const arc = theta === 2 * Math.PI
      ? 'a' + r + ' ' + r + ' 0 1 1 0 ' + 2*r + 'a' + r + ' ' + r + ' 0 1 1 0 ' + -2*r
      : 'A' + r + ' ' + r + ' 0 ' + (theta > Math.PI ? 1 : 0) + ' 1 ' + (110+r*Math.sin(theta)) + ' ' + (110-r*Math.cos(theta))
    const d = 'M110 ' + (110-r) + arc
    document.querySelector('#sector-fill').setAttribute('d', d + ' L110 110Z')
    document.querySelector('#sector-arc').setAttribute('d', d)
    document.querySelector('#sector-circle').setAttribute('r', r)
  }
  angle.addEventListener('input', draw)
  radius.addEventListener('input', draw)
  draw()
}

export function widget(plan) {
  if (['guided-board', 'visual-plan'].includes(plan.board?.component)) return plan.scene.content.html
  const { targets, variables } = plan.evidence.action
  const controls = variables.map(({ name }, i) => [name, targets[i]])
  const options = { controls, targets, duration: plan.playback_policy.effect_auto_clear_ms }
  const prediction = plan.cue_user ? "" : (plan.display_prompt ?? plan.evidence.prediction?.prompt ?? "").replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  let html = plan.scene.content.html
  if (targets.includes('#angle-slider') && targets.includes('#sector-area-display') && !html.includes('<svg')) {
    html = html.replace('<h2>', `<svg viewBox="0 0 220 220" role="img" aria-label="扇形面积和弧长" style="float:right;width:32%">
      <circle id="sector-circle" cx="110" cy="110" fill="#edf7fa" stroke="#456177"/>
      <path id="sector-fill" fill="#76d6c9"/><path id="sector-arc" fill="none" stroke="#9c3e0c" stroke-width="5"/>
      </svg><h2>`).replace('</body>', `<script>(${sector.toString()})()</script></body>`)
  }
  return html.replace('<body>', `<style>
    body{font:clamp(14px,2vw,20px)/1.35 system-ui;color:#153655;background:#f4f8fa;margin:0 auto;width:92%;max-width:740px}
    h2,p{margin:.45em 0}label{display:grid;align-items:center;grid-template-columns:7em minmax(0,1fr) 3em;gap:.55em}
    input{width:100%;height:42px;margin:0;accent-color:#087d74;touch-action:none}
    [data-effect]{outline:3px solid #ec951b;outline-offset:2px;border-radius:5px;background:#fff4d4}
    output{display:block;color:#174377}output:empty{display:none}
    </style><body><p>${prediction}</p>`).replace('</body>', `<output></output>
    <script>(${receiveActions.toString()})(${JSON.stringify(options).replaceAll('<', '\\u003c')})</script></body>`)
}
