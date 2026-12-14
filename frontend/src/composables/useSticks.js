import {onScopeDispose, shallowReactive, watchSyncEffect} from 'vue'
import {useEventListener} from '@vueuse/core'

// A fresh neutral position is mandatory after every interrupted gesture.
export function useSticks({set, pose, ready}) {
  const axes = [0,0,0,0]
  const down = new Map()
  const state = shallowReactive({selected:null, visible:false, available:false, blocked:true})
  let raf = 0, neutral = false, last = '', oldMode = pose()
  const available = () => ready() && !document.hidden && document.hasFocus() &&
    !document.activeElement?.closest('input,textarea,select,dialog,[contenteditable=true]')
  const supported = pad => pad?.connected && pad.mapping === 'standard' && pad.axes.length >= 4
  const pads = () => Array.from(navigator.getGamepads?.() || []).filter(supported)

  function cancel() {
    neutral = false
    last = ''
    axes.fill(0)
    for (const stick of down.values()) stick.firstElementChild.style.transform = ''
    down.clear()
  }
  function release() {
    const active = last
    cancel()
    if (active) set([])
  }
  function apply(values) {
    const relevant = pose() ? values.slice(2,4) : values.slice(0,3)
    if (!available() || !relevant.every(v => Number.isFinite(v) && Math.abs(v)<=1)) return release()
    const deadzone = pose() ? .08 : .2
    if (relevant.every(v => Math.abs(v) < deadzone)) neutral = true
    if (!neutral) return
    const codes = []
    let target
    if (pose()) {
      // Keep analog travel for attitude only. The screen stick has a physical
      // center on release, while gamepad axes can drift near neutral.
      const dz = state.selected === null ? 0 : deadzone
      const scale = v => Math.sign(v) * Math.max(0, Math.abs(v) - dz) / (1 - dz)
      target = [scale(values[3]), -scale(values[2])]
      if (target[0]) codes.push(target[0] < 0 ? 'KeyJ' : 'KeyL')
      if (target[1]) codes.push(target[1] > 0 ? 'KeyU' : 'KeyO')
    } else {
      function axis(value,negative,positive) {
        if (value <= -.42) codes.push(negative)
        if (value >= .42) codes.push(positive)
      }
      axis(values[1],'KeyW','KeyS')
      axis(values[0],'KeyA','KeyD')
      axis(values[2],'KeyZ','KeyC')
    }
    const next = codes.length ? (target || codes).join('+') : ''
    if (last === next) return
    last = next
    if (!set(codes, target)) {cancel();set([])}
  }
  function disablePad() {
    if (state.selected === null) return
    state.selected = null
    cancelAnimationFrame(raf)
    release()
  }
  function sample() {
    const pad = pads().find(p => p.index === state.selected)
    if (!pad || !available()) return disablePad()
    apply(pad.axes)
    if (state.selected !== null) raf = requestAnimationFrame(sample)
  }
  function update() {
    const mode = pose()
    if (mode !== oldMode) {cancel();oldMode = mode}
    const blocked = !available() && !last
    if (blocked) {
      disablePad()
      state.visible = false
      cancel()
    }
    state.blocked = blocked
  }
  function detect() {
    if (state.selected !== null && !pads().some(p => p.index === state.selected)) disablePad()
    state.available = !!pads().length
  }
  function togglePad() {
    if (state.selected !== null) return disablePad()
    const pad = pads()[0]
    if (!pad || !available()) return
    release()
    state.visible = false
    state.selected = pad.index
    sample()
  }
  function toggle() {
    disablePad()
    release()
    state.visible = !state.visible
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
  function start(event) {
    const stick = event.currentTarget
    if (event.button !== 0 || !available() || state.selected !== null || [...down.values()].includes(stick)) return
    event.preventDefault()
    if (!down.size) neutral = true
    down.set(event.pointerId,stick)
    stick.setPointerCapture(event.pointerId)
    move(event)
  }
  function end(event) {
    if (!down.delete(event.pointerId)) return
    const stick = event.currentTarget
    const j = Number(stick.dataset.stick)*2
    axes[j] = axes[j+1] = 0
    stick.firstElementChild.style.transform = ''
    apply(axes)
  }
  function lost(event) {
    if (down.has(event.pointerId)) release()
  }
  useEventListener(window, 'gamepadconnected', detect)
  useEventListener(window, 'gamepaddisconnected', detect)
  useEventListener(window, 'blur', disablePad)
  useEventListener(window, 'focus', update)
  detect()
  watchSyncEffect(update)
  onScopeDispose(disablePad)
  return {state, togglePad, toggle, start, move, end, lost, cancel}
}
