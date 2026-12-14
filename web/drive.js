// The session owns the telemetry. A manual view selection survives reconnection.
window.as2Cockpit = panel => {
  const el = id => document.getElementById(id)
  const manual = Vue.ref(null), hud = Vue.ref(true)
  const connected = Vue.computed(() => Boolean(panel.current.connected))
  const view = Vue.computed(() => manual.value || (connected.value ? 'video' : 'model'))
  el('metrics').onclick = () => {
    el('instruments').open = true
    el('instruments').scrollIntoView({block:'nearest'})
  }
  const angle = index => {
    const degrees = panel.current.state?.rpy_deg?.[index]
    return Number.isFinite(degrees) ? degrees.toFixed(1) + '°' : '—'
  }
  const hudApp = Vue.createApp({setup:() => ({manual, view, angle, panel}), render:AS2Views.driveHud})
  hudApp.mount(el('drive-views'))
  Vue.onScopeDispose(() => hudApp.unmount())
  el('hud-toggle').onclick = () => { hud.value = !hud.value }
  Vue.watchSyncEffect(() => {
    el('drive-stage').dataset.view = view.value
    el('metrics').hidden = el('instruments').hidden = !connected.value
    el('hud-toggle').setAttribute('aria-pressed', String(hud.value))
    el('hud').hidden = !connected.value || !hud.value
  })
  let twin
  Vue.watchEffect(async onCleanup => {
    const data = panel.current
    if (data.warning && !data.connected) document.querySelector('.drive-side').scrollTop = 0
    if (view.value === 'video') return
    let stale = false
    onCleanup(() => { stale = true })
    twin ??= import('/drive-twin.js').then(module => module.init()).catch(() => {
      el('rig-source').textContent = '三维模型不可用'
    })
    const render = await twin
    if (!stale) render?.(data)
  })
}
