// Layout for /real. Existing elements keep their original SDK and keyboard handlers.
window.as2Cockpit = (() => {
  const el = id => document.getElementById(id)
  const q = selector => document.querySelector(selector)
  const stage = el('drive-stage')
  const rail = q('.rail')
  for (const link of rail.querySelectorAll('a')) {
    link.title = link.textContent.trim()
    link.setAttribute('aria-label', link.title)
  }
  const railToggle = el('rail-toggle')
  function showRail(expanded) {
    document.body.classList.toggle('rail-folded', !expanded)
    railToggle.setAttribute('aria-expanded', String(expanded))
    railToggle.title = expanded ? '收起导航' : '展开导航'
    railToggle.setAttribute('aria-label', railToggle.title)
  }
  showRail(true)
  railToggle.onclick = () => showRail(document.body.classList.contains('rail-folded'))
  el('immersive').onclick = event => {
    const on = document.body.classList.toggle('immersive')
    event.currentTarget.setAttribute('aria-pressed',String(on))
    event.currentTarget.title = on ? '退出沉浸模式' : '沉浸模式'
  }
  el('drive-tools-slot').append(q('.control-header-actions'))
  el('drive-state').append(q('.device-status'))
  // Shift shortcuts also open the dialog when its button list is collapsed.
  el('driver').append(el('sdk-dialog'))
  // Split the existing grids before setupLayouts binds the key nodes.
  const basic = q('.stance-group .paired')
  const gait = basic.cloneNode(false)
  basic.dataset.keys = 'Digit1 Digit2 KeyN KeyM Digit3 Digit4'
  gait.dataset.keys = 'Digit6 Digit7 Digit8 Digit9 Digit0'
  el('stance-title').textContent = '快捷动作'
  const extra = document.createElement('details')
  extra.className = 'extra action-group'
  const label = document.createElement('summary')
  label.textContent = '步态与机身调节'
  extra.append(label,gait,q('.movement-group .paired'),q('.body-group'))
  el('action-groups').append(extra)
  el('mode-toggle').title = '切换行走与姿态（V）'
  document.addEventListener('DOMContentLoaded', () => {
    el('keyboard-tray').append(q('.keyboard-scroll'))
  })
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
