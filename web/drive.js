// Layout for /real. Existing elements keep their original SDK and keyboard handlers.
window.as2Cockpit = (() => {
  const el = id => document.getElementById(id)
  const q = selector => document.querySelector(selector)
  const stage = el('drive-stage')
  el('metrics').onclick = () => {
    el('instruments').open = true
    el('instruments').scrollIntoView({block:'nearest'})
  }
  let latest = {}, twin, userView = false, connected = false
  function view(name) {
    stage.dataset.view = name
    for (const button of document.querySelectorAll('button[data-view]')) {
      button.setAttribute('aria-pressed',String(button.dataset.view === name))
    }
    if (name === 'video') return
    twin ??= import('/drive-twin.js').then(module => module.init()).catch(() => {
      el('rig-source').textContent = '三维模型不可用'
    })
    twin.then(render => render?.(latest))
  }
  for (const button of document.querySelectorAll('button[data-view]')) {
    button.onclick = () => { userView = true; view(button.dataset.view) }
  }
  el('hud-toggle').onclick = event => {
    const on = event.currentTarget.getAttribute('aria-pressed') !== 'true'
    event.currentTarget.setAttribute('aria-pressed',String(on))
    el('hud').hidden = !on || !connected
  }
  let initial = true
  function update(data) {
    if (latest === data) return
    latest = data
    const online = Boolean(data.connected)
    if (initial || connected !== online) {
      initial = false
      connected = online
      if (!userView) view(online ? 'video' : 'model')
      el('metrics').hidden = el('instruments').hidden = !online
      el('hud').hidden = !online || el('hud-toggle').getAttribute('aria-pressed') !== 'true'
    }
    el('frame-age').textContent = data.age_ms == null ? '—' : data.age_ms + ' ms'
    for (const [j,axis] of ['roll','pitch','yaw'].entries()) {
      const v = data.state?.rpy_deg?.[j]
      el('hud-'+axis).textContent = Number.isFinite(v) ? v.toFixed(1)+'°' : '—'
    }
    if (stage.dataset.view !== 'video') twin?.then(render => render?.(latest))
    if (data.warning && !data.connected) q('.drive-side').scrollTop = 0
  }
  return {update}
})()
