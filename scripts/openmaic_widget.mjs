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
        if (Number.isFinite(value) && value >= +input.min && value <= +input.max) {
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

export function widget(plan) {
  const { targets, variables } = plan.evidence.action
  const controls = variables.map(({ name }, i) => [name, targets[i]])
  const options = { controls, targets, duration: plan.playback_policy.effect_auto_clear_ms }
  const prediction = (plan.evidence.prediction?.prompt ?? "").replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  return plan.scene.content.html.replace('<body>', `<style>
    body{font:clamp(14px,2vw,20px)/1.35 system-ui;color:#153655;margin:0 auto;width:92%;max-width:740px}
    h2,p{margin:.45em 0}label{display:grid;align-items:center;grid-template-columns:7em minmax(0,1fr) 3em;gap:.55em}
    input{width:100%;height:42px;margin:0;accent-color:#087d74;touch-action:none}
    [data-effect]{outline:3px solid #ec951b;outline-offset:2px;border-radius:5px;background:#fff4d4}
    output{display:block;color:#174377}output:empty{display:none}
    </style><body><p>${prediction}</p>`).replace('</body>', `<output></output>
    <script>(${receiveActions.toString()})(${JSON.stringify(options).replaceAll('<', '\\u003c')})</script></body>`)
}
