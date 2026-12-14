'use strict'

// Only directional events enter the existing live control state machine.
// A fresh neutral position is mandatory after every interrupted gesture.
window.bindDriveSticks = ({set, pose, ready}) => {
  const surface = document.getElementById('sticks')
  const sticks = Array.from(surface.querySelectorAll('[data-stick]'))
  const toggle = document.getElementById('stick-toggle')
  const padButton = document.getElementById('pad-toggle')
  const layout = document.getElementById('group-view')
  const axes = [0,0,0,0]
  const down = new Map()
  const padState = Vue.shallowReactive({selected:null, visible:false})
  let raf = 0, neutral = false, last = '', oldMode = pose()
  Vue.watchSyncEffect(() => {
    const active = padState.selected !== null
    padButton.setAttribute('aria-pressed',String(active))
    padButton.title = active ? '停用手柄' : '启用手柄'
    padButton.setAttribute('aria-label',padButton.title)
    surface.hidden = !padState.visible
    toggle.setAttribute('aria-pressed',String(padState.visible))
  })
  const available = () => ready() && !document.hidden && document.hasFocus() &&
    !document.activeElement?.closest('input,textarea,select,dialog,[contenteditable=true]') &&
    layout.getAttribute('aria-pressed') === 'true'
  const supported = pad => pad?.connected && pad.mapping === 'standard' && pad.axes.length >= 4
  const pads = () => Array.from(navigator.getGamepads?.() || []).filter(supported)

  function cancel() {
    neutral = false
    last = ''
    axes.fill(0)
    down.clear()
    sticks.forEach(s => s.firstElementChild.style.transform = '')
  }
  function release() {
    const active = last
    cancel()
    if (active) set([])
  }
  function apply(values) {
    const relevant = pose() ? values.slice(2,4) : values.slice(0,3)
    if (!available() || !relevant.every(v => Number.isFinite(v) && Math.abs(v)<=1)) return release()
    if (relevant.every(v => Math.abs(v)<.2)) neutral = true
    if (!neutral) return
    const codes = []
    function axis(value,negative,positive) {
      if (value <= -.42) codes.push(negative)
      if (value >= .42) codes.push(positive)
    }
    if (pose()) {
      axis(values[3],'KeyJ','KeyL')
      axis(values[2],'KeyU','KeyO')
    } else {
      axis(values[1],'KeyW','KeyS')
      axis(values[0],'KeyA','KeyD')
      axis(values[2],'KeyZ','KeyC')
    }
    const next = codes.join('+')
    if (last === next) return
    last = next
    if (!set(codes)) {cancel();set([])}
  }
  function disablePad() {
    if (padState.selected === null) return
    padState.selected = null
    cancelAnimationFrame(raf)
    release()
  }
  function sample() {
    const pad = pads().find(p => p.index === padState.selected)
    if (!pad || !available()) return disablePad()
    apply(pad.axes)
    if (padState.selected !== null) raf = requestAnimationFrame(sample)
  }
  function update() {
    const mode = pose()
    if (mode !== oldMode) {cancel();oldMode = mode}
    sticks[0].hidden = mode
    sticks[0].querySelector('b').textContent = '前后 / 横移'
    sticks[1].querySelector('b').textContent = mode ? '抬头 / 左右摆' : '转向'
    const blocked = !available() && !last
    if (blocked) {
      disablePad()
      padState.visible = false
      cancel()
    }
    padButton.disabled = toggle.disabled = blocked
  }
  function detect() {
    if (padState.selected !== null && !pads().some(p => p.index === padState.selected)) disablePad()
    padButton.hidden = !pads().length
  }
  padButton.onclick = () => {
    if (padState.selected !== null) return disablePad()
    const pad = pads()[0]
    if (!pad || !available()) return
    release()
    padState.visible = false
    padState.selected = pad.index
    sample()
  }
  toggle.onclick = () => {
    disablePad()
    release()
    padState.visible = !padState.visible
  }
  function move(event) {
    const stick = down.get(event.pointerId)
    if (!stick) return
    const rect = stick.getBoundingClientRect()
    const r = rect.width*.29
    const x = event.clientX - rect.left - rect.width/2
    const y = event.clientY - rect.top - rect.height/2
    const scale = Math.max(r,Math.hypot(x,y))
    const j = Number(stick.dataset.stick)*2
    axes[j] = x/scale
    axes[j+1] = y/scale
    stick.firstElementChild.style.transform = 'translate('+r*x/scale+'px,'+r*y/scale+'px)'
    apply(axes)
  }
  for (const stick of sticks) {
    stick.onpointerdown = event => {
      if (event.button !== 0 || !available() || padState.selected !== null || [...down.values()].includes(stick)) return
      event.preventDefault()
      if (!down.size) neutral = true
      down.set(event.pointerId,stick)
      stick.setPointerCapture(event.pointerId)
      move(event)
    }
    stick.onpointermove = move
    stick.onpointerup = event => {
      if (!down.delete(event.pointerId)) return
      const j = Number(stick.dataset.stick)*2
      axes[j] = axes[j+1] = 0
      stick.firstElementChild.style.transform = ''
      apply(axes)
    }
    stick.onlostpointercapture = stick.onpointercancel = e => {if (down.has(e.pointerId)) release()}
    stick.oncontextmenu = e => e.preventDefault()
  }
  document.getElementById('keyboard-view').addEventListener('click',() => {
    release()
    disablePad()
    padState.visible = false
  })
  document.getElementById('group-view').addEventListener('click',() => queueMicrotask(update))
  window.addEventListener('gamepadconnected',detect)
  window.addEventListener('gamepaddisconnected',detect)
  window.addEventListener('blur',disablePad)
  window.addEventListener('focus',update)
  detect()
  Vue.onScopeDispose(disablePad)
  return {update,cancel}
}
