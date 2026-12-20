import {onScopeDispose, shallowReactive, watchSyncEffect} from 'vue'
import {useEventListener} from '@vueuse/core'

// A fresh neutral position is mandatory after every interrupted gesture.
export function useSticks({set, ready}) {
  const axes = [0,0,0,0]
  const down = new Map()
  const state = shallowReactive({selected:null, visible:false, available:false, blocked:true})
  let raf = 0, neutral = false, last = ''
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
    const raw = values.slice(0,4)
    if (!available() || raw.length !== 4 || !raw.every(v => Number.isFinite(v) && Math.abs(v)<=1)) return release()
    const dz = state.selected === null ? 0 : .08
    const sample = raw.map((v,i) => {
      const value = Math.sign(v) * Math.max(0,Math.abs(v)-dz)/(1-dz)
      return i % 2 ? -value : value
    })
    const next = sample.some(Boolean) ? sample.join(',') : ''
    if (!next) neutral = true
    if (!neutral || last === next) return
    last = next
    if (!set(next ? sample : [])) release()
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
