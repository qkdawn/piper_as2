import {shallowReactive} from 'vue'

// The grid planner hosts its controls in a shadow root. Window listeners
// otherwise see the planner host when the user is actually editing a field.
export const keyTarget = event => event.composedPath?.()[0] ?? event.target
export const typing = event => event.defaultPrevented || event.isComposing || event.ctrlKey ||
  event.metaKey || event.altKey || keyTarget(event)?.closest?.(
    'input,select,textarea,[contenteditable]:not([contenteditable="false"])')
const keySource = ({code}) => code === 'NumpadEnter' ? 'Enter' : code

// One gesture recognizer for the grouped pad and the full keyboard. A source
// identifies a held key or pointer. A null source is a single, bounded tap.
export function useMotionInput({press, release, cancel, execute, active, canStart,
  isPose=()=>false, cancelPose, holdDelay=90}) {
  const pointers = shallowReactive(new Map())

  function clearPointers() {
    for (const pending of pointers.values()) clearTimeout(pending.timer)
    pointers.clear()
  }

  function pointerDown(button, event) {
    const {button:mouse, pointerId:id} = event
    const pose = isPose(button)
    if (mouse !== 0 || button.disabled || (!pose && !button.key)) return
    if (!pose && (pointers.has(id) || !canStart(event))) return
    event.currentTarget.focus({preventScroll:true})
    event.currentTarget.setPointerCapture(id)
    if (pose) return press(button, id)
    const pending = {button, held:false}
    pointers.set(id, pending)
    function hold() {
      if (pointers.get(id) !== pending) return
      pending.held = true
      press(button, id)
    }
    if (active()) hold()
    else pending.timer = setTimeout(hold, holdDelay)
  }

  function pointerUp(button, {pointerId:id}) {
    if (isPose(button)) return release(id)
    const pending = pointers.get(id)
    if (pending?.button !== button) return
    pointers.delete(id)
    clearTimeout(pending.timer)
    if (pending.held) release(id)
    else if (!active() && !pointers.size) press(button, null)
  }

  function pointerCancel(button, {pointerId:id}) {
    if (isPose(button)) return cancelPose(button, id)
    if (pointers.get(id)?.button === button) cancel()
  }

  function click(button, event) {
    const pose = isPose(button)
    if (!pose && !button.key) return execute(button)
    // Pointer taps are consumed on release. Keep assistive clicks.
    if (event.detail || event.pointerType) return
    if (!pose) return press(button, null)
    press(button, 'click')
    release('click')
  }

  function keyDown(button, event) {
    if (typing(event) || event.shiftKey) return
    event.preventDefault()
    if (!event.repeat) press(button, keySource(event))
  }

  // Enter on a focused direction must not generate repeated click/tap commands.
  function enter(button, event) {
    if (!button.key && !isPose(button)) return
    keyDown(button, event)
    event.preventDefault()
  }
  const keyUp = event => release(keySource(event))
  return {pointers, clearPointers, pointerDown, pointerUp, pointerCancel, click, keyDown, keyUp, enter}
}
